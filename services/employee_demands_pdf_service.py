"""
M-One Employee Demands PDF Service (services/employee_demands_pdf_service.py)
Gera o Relatório Executivo de Alinhamento e Demandas por Colaborador em PDF via ReportLab.
Cada colaborador é exibido em um card estruturado com status de alinhamento e demandas na íntegra.
"""

from __future__ import annotations

import io
import json
from typing import Any, Dict, List, Tuple
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

_STATUS_THEME = {
    "aligned": ("ALINHADO", colors.HexColor("#065f46"), colors.HexColor("#d1fae5"), colors.HexColor("#10b981")),
    "attention": ("ATENÇÃO", colors.HexColor("#92400e"), colors.HexColor("#fef3c7"), colors.HexColor("#f59e0b")),
    "critical": ("CRÍTICO", colors.HexColor("#991b1b"), colors.HexColor("#fee2e2"), colors.HexColor("#ef4444")),
    "pending": ("PENDENTE", colors.HexColor("#475569"), colors.HexColor("#f1f5f9"), colors.HexColor("#94a3b8")),
}

_LEADER_LABELS = {
    "jam": "Jam Penitenti (Diretoria)",
    "geysa": "Geysa (Diretoria)",
    "fauzer": "Fauzer (Sistemas & Marketing)",
    "all": "Visão Geral da Diretoria",
}

_URGENCY_HEX = {
    "alta": "#dc2626",
    "media": "#d97706",
    "normal": "#0284c7",
}


def _safe_html(text: Any) -> str:
    """Escapa texto para Paragraph do ReportLab preservando quebras de linha."""
    return escape(str(text or "").strip()).replace("\n", "<br/>")


def _fetch_employee_scores(cycle_id: int) -> Dict[str, Dict[str, Any]]:
    """Busca score da IA e cargo de cada colaborador no ciclo."""
    from database import db
    from services.employee_reports_service import _is_pg

    out: Dict[str, Dict[str, Any]] = {}
    with db() as conn:
        pg = _is_pg(conn)
        ph = "%s" if pg else "?"
        rows = conn.execute(
            f"SELECT employee_key, employee_name, role_title, evaluation_json FROM maj_employee_reports WHERE cycle_id = {ph} ORDER BY employee_name ASC",
            (cycle_id,),
        ).fetchall()
    for r in rows:
        d = dict(r)
        raw_eval = d.get("evaluation_json") or "{}"
        try:
            ev = json.loads(raw_eval) if isinstance(raw_eval, str) else (raw_eval or {})
        except Exception:
            ev = {}
        ek = d.get("employee_key") or ""
        out[ek] = {
            "employee_name": d.get("employee_name") or ek.capitalize(),
            "role_title": d.get("role_title") or "",
            "score_total": ev.get("score_total"),
        }
    return out


def _build_employee_cards_data(consolidated: Dict[str, Any], scores_map: Dict[str, Dict[str, Any]], leader: str) -> List[Dict[str, Any]]:
    """Agrupa status de alinhamento, demandas da IA e demandas manuais por colaborador."""
    cards: Dict[str, Dict[str, Any]] = {}

    def _ensure(emp_key: str, emp_name: str = "", role_title: str = "") -> Dict[str, Any]:
        if emp_key not in cards:
            sc = scores_map.get(emp_key, {})
            cards[emp_key] = {
                "employee_key": emp_key,
                "employee_name": emp_name or sc.get("employee_name") or emp_key.capitalize(),
                "role_title": role_title or sc.get("role_title") or "",
                "score_total": sc.get("score_total"),
                "status": "pending",
                "diagnoses": [],
                "ai_demands": [],
                "manual_demands": [],
            }
        return cards[emp_key]

    # 1. Status de alinhamento
    if leader in ("jam", "geysa", "fauzer"):
        for st in consolidated.get(f"status_{leader}", []):
            c = _ensure(st["employee_key"], st.get("employee_name", ""), st.get("role_title", ""))
            c["status"] = st.get("status") or "pending"
            diag = (st.get("diagnosis") or "").strip()
            if diag:
                c["diagnoses"].append(diag)
    else:
        priority = {"critical": 3, "attention": 2, "aligned": 1, "pending": 0}
        for lk, llabel in (("jam", "Jam"), ("geysa", "Geysa"), ("fauzer", "Fauzer")):
            for st in consolidated.get(f"status_{lk}", []):
                c = _ensure(st["employee_key"], st.get("employee_name", ""), st.get("role_title", ""))
                st_val = st.get("status") or "pending"
                if priority.get(st_val, 0) > priority.get(c["status"], 0):
                    c["status"] = st_val
                diag = (st.get("diagnosis") or "").strip()
                if diag:
                    c["diagnoses"].append(f"{llabel}: {diag}")

    # 2. Demandas e questionamentos detectados pela IA
    ad = consolidated.get("ai_demands") or {}
    if leader == "fauzer":
        ai_items = ad.get("fauzer", []) + ad.get("compartilhada", [])
    elif leader in ("jam", "geysa"):
        ai_items = ad.get("jam_geysa", []) + ad.get("compartilhada", [])
    else:
        ai_items = ad.get("all", [])

    for dm in ai_items:
        c = _ensure(dm.get("employee_key", ""), dm.get("employee_name", ""), dm.get("role_title", ""))
        c["ai_demands"].append(dm)

    # 3. Demandas manuais atribuídas
    manual_keys = [leader] if leader in ("jam", "geysa", "fauzer") else ["jam", "geysa", "fauzer"]
    for lk in manual_keys:
        for it in consolidated.get(lk, []):
            c = _ensure(it.get("employee_key", ""), it.get("employee_name", ""), it.get("role_title", ""))
            prefix = f"[{lk.upper()}] " if leader == "all" else ""
            c["manual_demands"].append(f"{prefix}{it.get('demand', '')}")

    return sorted(cards.values(), key=lambda x: x["employee_name"].lower())


def build_cycle_demands_pdf(cycle_id: int, leader: str = "all") -> Tuple[io.BytesIO, str]:
    """Constrói PDF estruturado com cards por colaborador e retorna (BytesIO, filename)."""
    from services.employee_report_dispatch_service import get_consolidated_cycle_demands
    from services.employee_reports_service import get_brasilia_now

    leader = leader if leader in _LEADER_LABELS else "all"
    consolidated = get_consolidated_cycle_demands(cycle_id)
    scores_map = _fetch_employee_scores(cycle_id)
    employees = _build_employee_cards_data(consolidated, scores_map, leader)

    cycle_title = consolidated.get("cycle_title") or f"Ciclo #{cycle_id}"
    generated_at = get_brasilia_now().strftime("%d/%m/%Y %H:%M")

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=13 * mm,
        rightMargin=13 * mm,
        topMargin=13 * mm,
        bottomMargin=15 * mm,
        title=f"Relatório de Alinhamento e Demandas - {cycle_title}",
    )

    styles = getSampleStyleSheet()
    header_title = ParagraphStyle("HTitle", parent=styles["Heading1"], fontSize=13, leading=16, textColor=colors.white, spaceAfter=2)
    header_sub = ParagraphStyle("HSub", parent=styles["Normal"], fontSize=8.5, leading=11, textColor=colors.HexColor("#cbd5e1"))
    kpi_num = ParagraphStyle("KpiNum", parent=styles["Normal"], fontSize=13, leading=15, textColor=colors.HexColor("#0f172a"), alignment=1)
    kpi_lbl = ParagraphStyle("KpiLbl", parent=styles["Normal"], fontSize=7.5, leading=10, textColor=colors.HexColor("#64748b"), alignment=1)

    emp_name_st = ParagraphStyle("EmpName", parent=styles["Normal"], fontSize=11, leading=14, textColor=colors.HexColor("#0f172a"))
    emp_role_st = ParagraphStyle("EmpRole", parent=styles["Normal"], fontSize=8, leading=10, textColor=colors.HexColor("#64748b"))
    body_st = ParagraphStyle("CardBody", parent=styles["Normal"], fontSize=8.5, leading=12, textColor=colors.HexColor("#1e293b"))
    muted_st = ParagraphStyle("CardMuted", parent=styles["Normal"], fontSize=8, leading=11, textColor=colors.HexColor("#64748b"))
    quote_st = ParagraphStyle("CardQuote", parent=styles["Normal"], fontSize=8.5, leading=12, textColor=colors.HexColor("#0f172a"))

    story: List[Any] = []

    # Cabeçalho Executivo
    banner = Table(
        [[
            Paragraph(f"<b>MAJ MOBILIDADE • RELATÓRIO DE ALINHAMENTO E DEMANDAS</b>", header_title),
        ], [
            Paragraph(
                f"<b>{_safe_html(cycle_title)}</b> &nbsp;|&nbsp; Filtro: <b>{_safe_html(_LEADER_LABELS[leader])}</b> &nbsp;|&nbsp; Gerado em: {_safe_html(generated_at)}",
                header_sub,
            ),
        ]],
        colWidths=[184 * mm],
    )
    banner.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#0f172a")),
        ("LEFTPADDING", (0, 0), (-1, -1), 10),
        ("RIGHTPADDING", (0, 0), (-1, -1), 10),
        ("TOPPADDING", (0, 0), (-1, 0), 9),
        ("BOTTOMPADDING", (0, -1), (-1, -1), 9),
    ]))
    story.append(banner)
    story.append(Spacer(1, 4 * mm))

    # Resumo KPI
    total_emp = len(employees)
    aligned_cnt = sum(1 for e in employees if e["status"] == "aligned")
    attention_cnt = sum(1 for e in employees if e["status"] in ("attention", "critical"))
    demands_cnt = sum(len(e["ai_demands"]) + len(e["manual_demands"]) for e in employees)

    kpi_tbl = Table(
        [[
            Paragraph(f"<b>{total_emp}</b><br/><font size='7' color='#64748b'>COLABORADORES</font>", kpi_num),
            Paragraph(f"<b><font color='#059669'>{aligned_cnt}</font></b><br/><font size='7' color='#64748b'>ALINHADOS</font>", kpi_num),
            Paragraph(f"<b><font color='#d97706'>{attention_cnt}</font></b><br/><font size='7' color='#64748b'>ATENÇÃO / CRÍTICO</font>", kpi_num),
            Paragraph(f"<b><font color='#0284c7'>{demands_cnt}</font></b><br/><font size='7' color='#64748b'>DEMANDAS / PENDÊNCIAS</font>", kpi_num),
        ]],
        colWidths=[46 * mm, 46 * mm, 46 * mm, 46 * mm],
    )
    kpi_tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#f8fafc")),
        ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#cbd5e1")),
        ("INNERGRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#e2e8f0")),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))
    story.append(kpi_tbl)
    story.append(Spacer(1, 5 * mm))

    # Cards por Colaborador
    for emp in employees:
        st_label, st_fg, st_bg, st_accent = _STATUS_THEME.get(emp["status"], _STATUS_THEME["pending"])
        score_txt = f" &nbsp;|&nbsp; IA: <b>{emp['score_total']}/100</b>" if emp.get("score_total") is not None else ""

        card_rows: List[List[Any]] = []
        # Linha 1: Nome destacado + Badge de Status
        badge_para = Paragraph(
            f"<font size='8'><b>{st_label}</b></font>",
            ParagraphStyle("Badge", parent=styles["Normal"], textColor=st_fg, alignment=1),
        )
        badge_box = Table([[badge_para]], colWidths=[28 * mm])
        badge_box.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), st_bg),
            ("BOX", (0, 0), (-1, -1), 0.6, st_accent),
            ("TOPPADDING", (0, 0), (-1, -1), 3),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ]))

        name_block = Paragraph(
            f"<b>{_safe_html(emp['employee_name'].upper())}</b>"
            f"<br/><font size='8' color='#64748b'>{_safe_html(emp['role_title'] or 'Colaborador')}{score_txt}</font>",
            emp_name_st,
        )
        head_tbl = Table([[name_block, badge_box]], colWidths=[148 * mm, 30 * mm])
        head_tbl.setStyle(TableStyle([
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("LEFTPADDING", (0, 0), (-1, -1), 0),
            ("RIGHTPADDING", (0, 0), (-1, -1), 0),
            ("TOPPADDING", (0, 0), (-1, -1), 0),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
        ]))
        card_rows.append([head_tbl])

        # Linha 2: Parecer / Diagnóstico (se houver)
        if emp["diagnoses"]:
            diag_html = "<br/>".join(f"• {_safe_html(d)}" for d in emp["diagnoses"])
            card_rows.append([Paragraph(f"<b>Parecer de Alinhamento:</b><br/>{diag_html}", body_st)])

        # Linha 3: Demandas / Questionamentos na íntegra
        if emp["ai_demands"]:
            for dm in emp["ai_demands"]:
                urg = (dm.get("urgency") or "normal").lower()
                uhex = _URGENCY_HEX.get(urg, "#0284c7")
                qlabel = (dm.get("question_label") or "").strip()
                qline = f"<br/><font size='7.5' color='#0284c7'><i>Pergunta: {_safe_html(qlabel)}</i></font>" if qlabel else ""
                card_rows.append([
                    Paragraph(
                        f"<font color='{uhex}'><b>[{urg.upper()}]</b></font> <b>{_safe_html(dm.get('title', ''))}</b>{qline}",
                        body_st,
                    )
                ])
                excerpt = (dm.get("excerpt") or "").strip()
                if excerpt:
                    q_box = Table([[Paragraph(_safe_html(excerpt), quote_st)]], colWidths=[174 * mm])
                    q_box.setStyle(TableStyle([
                        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#f8fafc")),
                        ("LINEBEFORE", (0, 0), (0, -1), 2.5, colors.HexColor("#0284c7")),
                        ("LEFTPADDING", (0, 0), (-1, -1), 7),
                        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                        ("TOPPADDING", (0, 0), (-1, -1), 4),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                    ]))
                    card_rows.append([q_box])

        if emp["manual_demands"]:
            m_html = "<br/>".join(f"• {_safe_html(m)}" for m in emp["manual_demands"])
            card_rows.append([Paragraph(f"<b>Ações / Tarefas Atribuídas:</b><br/>{m_html}", body_st)])

        if not emp["ai_demands"] and not emp["manual_demands"]:
            card_rows.append([Paragraph("<i>Nenhuma demanda ou questionamento pendente registrado neste ciclo.</i>", muted_st)])

        card_tbl = Table(card_rows, colWidths=[184 * mm])
        card_tbl.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), colors.white),
            ("BOX", (0, 0), (-1, -1), 0.7, colors.HexColor("#cbd5e1")),
            ("LINEBEFORE", (0, 0), (0, -1), 3.5, st_accent),
            ("LINEBELOW", (0, 0), (-1, 0), 0.5, colors.HexColor("#e2e8f0")),
            ("LEFTPADDING", (0, 0), (-1, -1), 9),
            ("RIGHTPADDING", (0, 0), (-1, -1), 8),
            ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ]))
        story.append(KeepTogether([card_tbl, Spacer(1, 4 * mm)]))

    def _draw_footer(canvas, _doc):
        canvas.saveState()
        canvas.setFont("Helvetica", 7.5)
        canvas.setFillColor(colors.HexColor("#64748b"))
        canvas.drawString(13 * mm, 8 * mm, f"M-One • Gestão Interna MAJ Mobilidade — {cycle_title}")
        canvas.drawRightString(197 * mm, 8 * mm, f"Página {canvas.getPageNumber()}")
        canvas.restoreState()

    doc.build(story, onFirstPage=_draw_footer, onLaterPages=_draw_footer)
    buf.seek(0)
    filename = f"relatorio_alinhamento_ciclo_{cycle_id}_{leader}.pdf"
    return buf, filename

"""
M-One Employee Reports Service (services/employee_reports_service.py)
Gerencia os ciclos semanais de reportes, submissões dos colaboradores, controle de prazos
e consolidação executiva para a reunião de diretoria da MAJ Mobilidade.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from database import db
from services.date_utils import format_brasilia_dt, get_brasilia_now, to_brasilia_naive
from services.employee_reports_data import (
    REPORTING_EMPLOYEES,
    generate_whatsapp_charge_url,
    get_reporting_employee_meta,
)

logger = logging.getLogger(__name__)

_reports_schema_ensured = False


def _is_pg(conn) -> bool:
    return hasattr(conn, "conn") or type(conn).__name__ == "PGConnWrapper"


def ensure_reports_schema():
    """Garante a criação das tabelas de ciclos e relatórios semanais."""
    global _reports_schema_ensured
    if _reports_schema_ensured:
        return

    with db() as conn:
        pg = _is_pg(conn)
        cycle_tbl = """CREATE TABLE IF NOT EXISTS maj_report_cycles (
            id SERIAL PRIMARY KEY, cycle_code VARCHAR(30) UNIQUE NOT NULL, title VARCHAR(150) NOT NULL,
            start_date VARCHAR(30) NOT NULL, deadline TIMESTAMP WITHOUT TIME ZONE NOT NULL,
            is_active BOOLEAN DEFAULT TRUE, notes TEXT DEFAULT '', created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT CURRENT_TIMESTAMP
        );""" if pg else """CREATE TABLE IF NOT EXISTS maj_report_cycles (
            id INTEGER PRIMARY KEY AUTOINCREMENT, cycle_code TEXT UNIQUE NOT NULL, title TEXT NOT NULL,
            start_date TEXT NOT NULL, deadline TIMESTAMP NOT NULL, is_active BOOLEAN DEFAULT 1, notes TEXT DEFAULT '', created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );"""
        rep_tbl = """CREATE TABLE IF NOT EXISTS maj_employee_reports (
            id SERIAL PRIMARY KEY, cycle_id INTEGER NOT NULL, user_id INTEGER, employee_key VARCHAR(50) NOT NULL,
            employee_name VARCHAR(100) NOT NULL, role_title VARCHAR(150) NOT NULL, answers_json TEXT NOT NULL DEFAULT '{}',
            status VARCHAR(30) NOT NULL DEFAULT 'draft', submitted_at TIMESTAMP WITHOUT TIME ZONE,
            updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT CURRENT_TIMESTAMP, UNIQUE(cycle_id, employee_key)
        );""" if pg else """CREATE TABLE IF NOT EXISTS maj_employee_reports (
            id INTEGER PRIMARY KEY AUTOINCREMENT, cycle_id INTEGER NOT NULL, user_id INTEGER, employee_key TEXT NOT NULL,
            employee_name TEXT NOT NULL, role_title TEXT NOT NULL, answers_json TEXT NOT NULL DEFAULT '{}',
            status TEXT NOT NULL DEFAULT 'draft', submitted_at TIMESTAMP, updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, UNIQUE(cycle_id, employee_key)
        );"""
        for stmt in [cycle_tbl, rep_tbl]:
            try:
                conn.executescript(stmt)
                conn.commit()
            except Exception as e:
                logger.debug("Schema stmt notice: %s", e)
        _reports_schema_ensured = True


def get_or_create_current_cycle() -> Dict[str, Any]:
    """Retorna o ciclo semanal ativo corrente ou cria um novo para a semana atual."""
    ensure_reports_schema()
    now = get_brasilia_now()
    iso_year, iso_week, _ = now.isocalendar()
    cycle_code = f"{iso_year}-W{iso_week:02d}"

    with db() as conn:
        pg = _is_pg(conn)
        placeholder = "%s" if pg else "?"
        cur = conn.execute(
            f"SELECT * FROM maj_report_cycles WHERE cycle_code = {placeholder} LIMIT 1",
            (cycle_code,)
        )
        row = cur.fetchone()
        if row:
            return dict(row)

        # Calcula a data de início (Segunda-feira) e deadline padrão (Sexta-feira 18:00)
        # weekday(): Monday is 0, Sunday is 6
        monday = now - timedelta(days=now.weekday())
        monday_str = monday.strftime("%Y-%m-%d")

        friday = monday + timedelta(days=4)
        deadline = datetime(friday.year, friday.month, friday.day, 18, 0, 0)
        cur_cnt = conn.execute("SELECT count(*) as c FROM maj_report_cycles").fetchone()
        next_num = ((cur_cnt["c"] if isinstance(cur_cnt, dict) else cur_cnt[0]) or 0) + 1
        title = f"Ciclo {next_num:02d} — Ciclo Semanal {iso_week:02d}/{iso_year}"

        if pg:
            conn.execute(
                """INSERT INTO maj_report_cycles (cycle_code, title, start_date, deadline, is_active)
                   VALUES (%s, %s, %s, %s, TRUE)""",
                (cycle_code, title, monday_str, deadline)
            )
        else:
            conn.execute(
                """INSERT INTO maj_report_cycles (cycle_code, title, start_date, deadline, is_active)
                   VALUES (?, ?, ?, ?, 1)""",
                (cycle_code, title, monday_str, deadline.strftime("%Y-%m-%d %H:%M:%S"))
            )
        conn.commit()

        cur2 = conn.execute(
            f"SELECT * FROM maj_report_cycles WHERE cycle_code = {placeholder} LIMIT 1",
            (cycle_code,)
        )
        new_row = cur2.fetchone()
        return dict(new_row) if new_row else {}


def update_cycle_deadline(cycle_id: int, new_deadline_str: str) -> bool:
    """Atualiza o prazo final de entrega de um ciclo específico."""
    ensure_reports_schema()
    try:
        # Tenta interpretar formato ISO ou datetime padrão
        cleaned_str = new_deadline_str.replace("T", " ")
        if len(cleaned_str) == 16:
            cleaned_str += ":00"
        parsed_dt = datetime.fromisoformat(cleaned_str)

        with db() as conn:
            pg = _is_pg(conn)
            placeholder = "%s" if pg else "?"
            val = parsed_dt if pg else parsed_dt.strftime("%Y-%m-%d %H:%M:%S")
            conn.execute(
                f"UPDATE maj_report_cycles SET deadline = {placeholder} WHERE id = {placeholder}",
                (val, cycle_id)
            )
            conn.commit()
            return True
    except Exception as e:
        logger.error("Erro ao atualizar prazo do ciclo %s: %s", cycle_id, e)
        return False


def get_all_cycles() -> List[Dict[str, Any]]:
    """Retorna todos os ciclos ordenados do mais recente para o mais antigo, com numeração sequencial."""
    ensure_reports_schema()
    with db() as conn:
        rows = conn.execute("SELECT * FROM maj_report_cycles ORDER BY start_date ASC, id ASC").fetchall()
        cycles_asc = [dict(r) for r in rows]
        for idx, c in enumerate(cycles_asc, start=1):
            c["cycle_num"] = idx
            c["cycle_num_str"] = f"{idx:02d}"
            t = c.get("title") or "Ciclo Semanal"
            if not t.lower().startswith("ciclo"):
                c["display_name"] = f"Ciclo {idx:02d} — {t} ({c.get('cycle_code')})"
            else:
                c["display_name"] = f"{t} ({c.get('cycle_code')})"
        return list(reversed(cycles_asc))


def get_all_employees_history_map() -> Dict[str, List[Dict[str, Any]]]:
    """Retorna o histórico consolidado de todos os colaboradores em uma única query ultra-rápida."""
    ensure_reports_schema()
    with db() as conn:
        sql = """SELECT r.*, c.cycle_code, c.title as cycle_title, c.start_date, c.deadline
            FROM maj_employee_reports r
            JOIN maj_report_cycles c ON r.cycle_id = c.id
            ORDER BY c.start_date DESC, c.id DESC"""
        rows = conn.execute(sql).fetchall() or []
        history_map: Dict[str, List[Dict[str, Any]]] = {k: [] for k in REPORTING_EMPLOYEES.keys()}
        for r in rows:
            d = dict(r)
            try:
                ans = json.loads(d.get("answers_json") or "{}")
            except Exception:
                ans = {}
            d["answers"] = ans
            sub = d.get("submitted_at")
            d["submitted_at_fmt"] = format_brasilia_dt(sub)
            k = (d.get("employee_key") or "").lower().strip()
            if k in history_map:
                idx = len(history_map[k])
                meta = get_reporting_employee_meta(k, existing_answers=ans, is_historical_cycle=(idx > 0))
                q_list = []
                if meta:
                    for q in meta.get("questions", []):
                        qid = q["id"]
                        q_list.append({
                            "id": qid,
                            "label": q.get("label", qid),
                            "help": q.get("help", ""),
                            "answer": (ans.get(qid) or "").strip(),
                        })
                d["questions"] = q_list
                history_map[k].append(d)
        return history_map


def get_employee_history(employee_key: str) -> List[Dict[str, Any]]:
    """Retorna o histórico de relatórios submetidos por um colaborador em todos os ciclos."""
    m = get_all_employees_history_map()
    return m.get((employee_key or "").lower().strip(), [])


def get_employee_report(cycle_id: int, employee_key: str) -> Dict[str, Any]:
    """Recupera a submissão de um colaborador para determinado ciclo."""
    ensure_reports_schema()
    with db() as conn:
        pg = _is_pg(conn)
        placeholder = "%s" if pg else "?"
        cur = conn.execute(
            f"SELECT * FROM maj_employee_reports WHERE cycle_id = {placeholder} AND employee_key = {placeholder} LIMIT 1",
            (cycle_id, employee_key.lower().strip())
        )
        row = cur.fetchone()
        if not row:
            return {}
        data = dict(row)
        data["submitted_at_fmt"] = format_brasilia_dt(data.get("submitted_at"))
        if isinstance(data.get("answers_json"), str):
            try:
                data["answers"] = json.loads(data["answers_json"])
            except Exception:
                data["answers"] = {}
        else:
            data["answers"] = data.get("answers_json") or {}
        return data


def save_or_submit_report(
    cycle_id: int,
    user_id: Optional[int],
    employee_key: str,
    answers: Dict[str, Any],
    is_draft: bool = False
) -> Dict[str, Any]:
    """Salva como rascunho ou submete oficialmente o relatório do colaborador."""
    ensure_reports_schema()
    meta = get_reporting_employee_meta(employee_key)
    if not meta:
        raise ValueError(f"Colaborador inválido: {employee_key}")

    now = get_brasilia_now()
    answers_str = json.dumps(answers, ensure_ascii=False)

    with db() as conn:
        pg = _is_pg(conn)
        placeholder = "%s" if pg else "?"

        # Busca dados do ciclo para checar prazo
        cur_c = conn.execute(
            f"SELECT * FROM maj_report_cycles WHERE id = {placeholder} LIMIT 1",
            (cycle_id,)
        )
        cycle = cur_c.fetchone()
        deadline = cycle["deadline"] if cycle else now

        # Define status
        is_fauzer = employee_key.lower().strip() == "fauzer"
        if is_draft:
            status = "draft"
            submitted_at = None
        else:
            # Normaliza deadline para Horário Oficial de Brasília
            deadline_dt = to_brasilia_naive(deadline) or now

            if is_fauzer or now <= deadline_dt:
                status = "submitted_on_time"
            else:
                status = "submitted_late"
            submitted_at = now if pg else now.strftime("%Y-%m-%d %H:%M:%S")

        # Verifica se já existe registro
        cur_r = conn.execute(
            f"SELECT id, submitted_at FROM maj_employee_reports WHERE cycle_id = {placeholder} AND employee_key = {placeholder} LIMIT 1",
            (cycle_id, employee_key)
        )
        existing = cur_r.fetchone()

        if existing:
            # Se já estava submetido e é rascunho, preserva a submissão original
            final_submitted_at = submitted_at if submitted_at else existing.get("submitted_at")
            if is_fauzer and not is_draft:
                final_status = "submitted_on_time"
            else:
                final_status = status if not is_draft else ("draft" if not existing.get("submitted_at") else "submitted_on_time")

            re_lock = (not is_draft and not is_fauzer)
            up_sql = f"""
                UPDATE maj_employee_reports
                SET user_id = {placeholder},
                    answers_json = {placeholder},
                    status = {placeholder},
                    submitted_at = {placeholder},
                    is_edit_unlocked = CASE WHEN {placeholder} THEN FALSE ELSE is_edit_unlocked END,
                    edit_request_status = CASE WHEN {placeholder} THEN NULL ELSE edit_request_status END,
                    updated_at = {placeholder}
                WHERE id = {placeholder}
            """
            conn.execute(
                up_sql,
                (user_id, answers_str, final_status, final_submitted_at, re_lock, re_lock, now, existing["id"])
            )
        else:
            ins_sql = f"""
                INSERT INTO maj_employee_reports
                (cycle_id, user_id, employee_key, employee_name, role_title, answers_json, status, submitted_at, updated_at)
                VALUES ({placeholder}, {placeholder}, {placeholder}, {placeholder}, {placeholder}, {placeholder}, {placeholder}, {placeholder}, {placeholder})
            """
            conn.execute(
                ins_sql,
                (cycle_id, user_id, employee_key, meta["name"], meta["role_title"], answers_str, status, submitted_at, now)
            )

        conn.commit()

    return get_employee_report(cycle_id, employee_key)


def get_cycle_submissions_summary(cycle_id: int) -> Dict[str, Any]:
    """Gera resumo consolidado das entregas para o Dashboard da Diretoria/Gerência."""
    ensure_reports_schema()
    with db() as conn:
        pg = _is_pg(conn)
        placeholder = "%s" if pg else "?"

        cur_c = conn.execute(f"SELECT * FROM maj_report_cycles WHERE id = {placeholder} LIMIT 1", (cycle_id,))
        cycle_row = cur_c.fetchone()
        cycle = dict(cycle_row) if cycle_row else {}

        cur_r = conn.execute(f"SELECT * FROM maj_employee_reports WHERE cycle_id = {placeholder}", (cycle_id,))
        reports_map = {r["employee_key"]: dict(r) for r in cur_r.fetchall()}

        active_sql = "SELECT LOWER(username) AS uname FROM users WHERE active IS TRUE" if pg else "SELECT LOWER(username) AS uname FROM users WHERE active = 1"
        active_usernames = {r["uname"] for r in (conn.execute(active_sql).fetchall() or []) if r.get("uname")}

    doc_links_map = {}
    try:
        from services.employee_doc_importer_service import get_all_doc_links
        doc_links_map = get_all_doc_links()
    except Exception:
        pass

    deadline = cycle.get("deadline")
    deadline_str = ""
    if isinstance(deadline, datetime):
        deadline_str = deadline.strftime("%d/%m/%Y às %H:%M")
    elif deadline:
        deadline_str = str(deadline)[:16]

    items = []
    counts = {
        "total": len(REPORTING_EMPLOYEES),
        "submitted_on_time": 0,
        "submitted_late": 0,
        "draft": 0,
        "exempt": 0,
        "pending": 0,
    }

    latest_c = get_or_create_current_cycle()
    is_historical_cycle = bool(latest_c and latest_c.get("id") and int(latest_c["id"]) != int(cycle_id))
    all_history = get_all_employees_history_map()

    for key in REPORTING_EMPLOYEES.keys():
        rep = reports_map.get(key)
        if key not in active_usernames and (not rep or rep.get("status") in (None, "pending", "draft")):
            continue
        answers = {}
        if rep:
            try:
                answers = json.loads(rep.get("answers_json") or "{}")
            except Exception:
                answers = {}

        meta = get_reporting_employee_meta(key, existing_answers=answers, is_historical_cycle=is_historical_cycle) or REPORTING_EMPLOYEES[key]

        # Determina estado
        status = rep.get("status") if rep else "pending"
        submitted_at = rep.get("submitted_at") if rep else None
        is_exempt = (status == "exempt")

        ex_type = (rep.get("exemption_type") or "") if rep else ""
        ex_reason = (rep.get("exemption_reason") or "") if rep else ""
        is_paternity = "patern" in ex_type.lower() or "patern" in ex_reason.lower()

        status_map = {
            "submitted_on_time": ("Enviado no Prazo", "bg-emerald-500/10 text-emerald-400 border border-emerald-500/30", "✅"),
            "submitted_late": ("Enviado com Atraso", "bg-amber-500/10 text-amber-400 border border-amber-500/30", "⚠️"),
            "draft": ("Rascunho Salvo", "bg-sky-500/10 text-sky-400 border border-sky-500/30", "📝"),
            "exempt": (
                ex_reason or "Ausência Justificada / Licença",
                "bg-sky-500/15 text-sky-400 border border-sky-500/40",
                "👶" if is_paternity else "⚖️"
            ),
        }
        status_label, badge_class, icon = status_map.get(status, ("Pendente", "bg-rose-500/10 text-rose-400 border border-rose-500/30", "⏳"))
        counts[status if status in counts else "pending"] += 1

        # Percentual de respostas preenchidas
        total_q = len(meta.get("questions", []))
        answered_q = sum(1 for q in meta.get("questions", []) if (answers.get(q["id"]) or "").strip())
        progress_pct = int((answered_q / total_q) * 100) if total_q else 0

        # Link do WhatsApp (suprimido se estiver isento/licença)
        wa_url = None
        if not is_exempt:
            wa_url = generate_whatsapp_charge_url(
                employee_name=meta["name"],
                phone=meta.get("phone", ""),
                cycle_title=cycle.get("title", "Semana Atual"),
                deadline_str=deadline_str or "Sexta-feira 18h",
                status_label=status_label
            )

        # Formatação amigável de data e lista estruturada de perguntas com respostas
        submitted_at_fmt = format_brasilia_dt(submitted_at)
        ai_eval_summary = ""
        if rep and rep.get("ai_evaluation_json"):
            try:
                ai_eval_summary = (json.loads(rep["ai_evaluation_json"]) or {}).get("summary", "")
            except Exception:
                ai_eval_summary = ""

        q_list = []
        for q in meta.get("questions", []):
            qid = q["id"]
            q_list.append({
                "id": qid,
                "label": q.get("label", qid),
                "help": q.get("help", ""),
                "answer": (answers.get(qid) or "").strip(),
            })

        items.append({
            "key": key,
            "name": meta["name"],
            "role_title": meta["role_title"],
            "area": meta["area"],
            "badge": meta["badge"],
            "badge_color": meta["badge_color"],
            "status": status,
            "status_label": status_label,
            "badge_class": badge_class,
            "icon": icon,
            "is_exempt": is_exempt,
            "exemption_type": ex_type,
            "exemption_reason": ex_reason,
            "exempted_by": (rep.get("exempted_by") or "") if rep else "",
            "exempted_at": (str(rep.get("exempted_at"))[:16]) if rep and rep.get("exempted_at") else "",
            "submitted_at": submitted_at_fmt,
            "answered_count": answered_q,
            "total_questions": total_q,
            "progress_percent": progress_pct,
            "whatsapp_url": wa_url,
            "answers": answers,
            "questions": q_list,
            "history": all_history.get(key, []),
            "google_doc_url": (rep.get("google_doc_url") if rep else None) or doc_links_map.get(key, {}).get("google_doc_url", ""),
            "docx_filename": (rep.get("docx_filename") if rep else None) or "",
            "uses_google_doc": (key != "fauzer"),
            "is_edit_unlocked": bool(rep.get("is_edit_unlocked")) if rep else False,
            "edit_request_status": rep.get("edit_request_status") if rep else None,
            "edit_request_reason": rep.get("edit_request_reason") if rep else "",
            "is_feedback_released": bool(rep.get("is_feedback_released")) if rep else False,
            "score_total": rep.get("score_total") if rep else None,
            "score_badge": (rep.get("score_badge") or "neutral") if rep else "neutral",
            "ai_summary": ai_eval_summary,
            "evaluated_at": format_brasilia_dt(rep.get("evaluated_at")) if (rep and rep.get("evaluated_at")) else None,
        })

    counts["total"] = len(items)
    active_total = max(counts["total"] - counts["exempt"], 0)
    total_submitted = counts["submitted_on_time"] + counts["submitted_late"]
    on_time_pct = int((counts["submitted_on_time"] / active_total) * 100) if active_total else 100
    total_completion_pct = int((total_submitted / active_total) * 100) if active_total else 100
    scored = [int(i["score_total"]) for i in items if i.get("score_total") is not None]

    return {
        "cycle": cycle,
        "deadline_str": deadline_str,
        "counts": counts,
        "active_total": active_total,
        "total_submitted": total_submitted,
        "on_time_percent": on_time_pct,
        "completion_percent": total_completion_pct,
        "ai_evaluated_count": len(scored),
        "ai_avg_score": round(sum(scored) / len(scored)) if scored else None,
        "employees": items,
    }


# Re-exporta para compatibilidade com rotas legadas mantendo arquivo < 500 linhas
from services.employee_reports_briefing_service import get_monday_consolidation_briefing

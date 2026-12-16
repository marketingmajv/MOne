"""
M-One Employee Demands AI Routing Service (services/employee_demands_ai_service.py)
Extrai e roteia demandas livres das respostas semanais para Jam/Geysa vs Fauzer.
"""

from __future__ import annotations

import json
import uuid
from typing import Any, Dict, List

VALID_OWNERS = {"jam_geysa", "fauzer", "compartilhada"}


def build_demands_routing_prompt_block() -> str:
    """Retorna instruções de matriz de competências para extração de demandas no Gemini."""
    return (
        "EXTRAÇÃO E ROTEAMENTO DE DEMANDAS E QUESTIONAMENTOS (OBRIGATÓRIO):\n"
        "Leia todas as respostas fornecidas pelo colaborador. Quando a resposta for apenas de alinhamento/status normal, resuma no campo 'summary'.\n"
        "Porém, SEMPRE que houver qualquer questionamento, pedido, bloqueio, falta de documento/CNPJ ou pendência (ex: 'falta isso', 'preciso daquilo', 'resolver isso', 'aguardando...', dúvidas), você DEVE evidenciar em 'detected_demands'.\n"
        "Classifique o campo 'owner' usando estritamente esta matriz:\n"
        "- 'jam_geysa': Administrativo, Fiscal, CNPJ, Nota Fiscal, Financeiro, Pagamentos, RH, Compras, Fornecedores, Estoque físico, Logística/Fretes, Oficina.\n"
        "- 'fauzer': Marketing, Tráfego Pago, Sistemas M-One, Automações, Catálogos (/outlet, /atacado, /show-room), IA, BotConversa.\n"
        "- 'compartilhada': Quando exigir ação conjunta de Diretoria Administrativa e Marketing/Sistemas.\n"
        "REGRA DO TEXTO NA ÍNTEGRA: Informe 'question_id' (ID exato da pergunta) e copie em 'excerpt' a RESPOSTA COMPLETA NA ÍNTEGRA daquela pergunta, sem resumir, sem cortar e sem parafrasear.\n"
        "Inclua no JSON o campo \"detected_demands\": [{\"id\": \"d1\", \"question_id\": \"id_da_pergunta\", \"title\": \"Título curto\", "
        "\"excerpt\": \"Resposta completa na íntegra do colaborador\", \"owner\": \"jam_geysa\", "
        "\"reason\": \"Motivo do direcionamento\", \"urgency\": \"alta|media|normal\"}]."
    )


def _match_triad_question(item: Dict[str, Any], triad: List[Dict[str, Any]]) -> Dict[str, Any] | None:
    """Encontra a pergunta original da tríade correspondente a uma demanda detectada."""
    qid = str(item.get("question_id") or "").strip()
    if qid:
        for q in triad:
            if str(q.get("id") or "").strip() == qid:
                return q
    excerpt_low = str(item.get("excerpt") or "").strip().lower()
    if excerpt_low and len(excerpt_low) >= 8:
        probe = excerpt_low[:40]
        for q in triad:
            ans = str(q.get("provided_answer") or "").strip()
            if ans and probe in ans.lower():
                return q
    return None


def normalize_detected_demands(raw_list: Any, triad: List[Dict[str, Any]] | None = None) -> List[Dict[str, str]]:
    """Normaliza lista de demandas extraídas pela IA, preservando o texto na íntegra."""
    if not isinstance(raw_list, list):
        return []
    out: List[Dict[str, str]] = []
    for idx, item in enumerate(raw_list, 1):
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or "").strip()
        if not title:
            continue
        owner = str(item.get("owner") or "jam_geysa").strip().lower()
        if owner not in VALID_OWNERS:
            owner = "jam_geysa"
        urg = str(item.get("urgency") or "normal").strip().lower()
        if urg not in {"alta", "media", "normal"}:
            urg = "normal"
        did = str(item.get("id") or f"d{idx}_{uuid.uuid4().hex[:6]}")
        qid = str(item.get("question_id") or "").strip()
        qlabel = str(item.get("question_label") or "").strip()
        excerpt = str(item.get("excerpt") or "").strip()
        if triad:
            matched_q = _match_triad_question(item, triad)
            if matched_q:
                qid = str(matched_q.get("id") or qid).strip()
                qlabel = str(matched_q.get("label") or qlabel).strip()
                full_ans = str(matched_q.get("provided_answer") or "").strip()
                if full_ans:
                    excerpt = full_ans
        out.append({
            "id": did,
            "question_id": qid,
            "question_label": qlabel[:160],
            "title": title[:160],
            "excerpt": excerpt[:4000],
            "owner": owner,
            "reason": str(item.get("reason") or "").strip()[:220],
            "urgency": urg,
        })
    return out


_JAM_GEYSA_RULES = (
    ("cnpj", "Pendência de CNPJ / cadastro fiscal", "alta"),
    ("nota", "Pendência de Nota Fiscal / faturamento", "alta"),
    ("sem motorista", "Falta de motorista para entregas/coletas", "alta"),
    ("motorista", "Demanda operacional envolvendo motorista", "media"),
    ("faltando", "Item faltante reportado pelo colaborador", "alta"),
    ("falta", "Falta de recurso/documento/item", "alta"),
    ("precisando", "Solicitação / necessidade reportada", "alta"),
    ("preciso", "Solicitação / necessidade reportada", "alta"),
    ("resolver", "Pendência que precisa ser resolvida", "alta"),
    ("aguardando", "Item aguardando liberação administrativa", "media"),
    ("pendência", "Pendência reportada pelo colaborador", "media"),
    ("pendencia", "Pendência reportada pelo colaborador", "media"),
    ("pendente", "Item pendente reportado", "media"),
    ("pagamento", "Demanda financeira / pagamento", "media"),
    ("boleto", "Demanda financeira / boleto", "media"),
    ("fornecedor", "Alinhamento com fornecedor", "media"),
    ("estoque", "Demanda de estoque físico", "media"),
    ("oficina", "Demanda operacional de oficina", "media"),
    ("frete", "Demanda logística / frete", "media"),
    ("documento", "Pendência de documentação", "media"),
    ("liberação", "Aguardando liberação", "media"),
    ("liberacao", "Aguardando liberação", "media"),
)

_FAUZER_RULES = (
    ("não sei", "Dúvida de processo / treinamento operacional", "media"),
    ("nao sei", "Dúvida de processo / treinamento operacional", "media"),
    ("dúvida", "Questionamento / dúvida operacional", "media"),
    ("duvida", "Questionamento / dúvida operacional", "media"),
    ("mercado pago", "Alinhamento de piloto / integração Mercado Pago", "media"),
    ("m-one", "Ajuste ou dúvida no sistema M-One", "media"),
    ("sistema", "Demanda de sistema / ferramenta", "media"),
    ("bling", "Integração / rotina no Bling ERP", "media"),
    ("tráfego", "Demanda de marketing / tráfego pago", "media"),
    ("catálogo", "Ajuste em catálogo online", "normal"),
    ("erro", "Relato de erro técnico / sistema", "alta"),
    ("automação", "Demanda de automação / fluxo", "media"),
    ("botconversa", "Demanda BotConversa / WhatsApp", "media"),
)


def fallback_extract_demands_from_triad(triad: List[Dict[str, Any]], emp_name: str) -> List[Dict[str, str]]:
    """Extrator determinístico de contingência que preserva os questionamentos na íntegra."""
    found: List[Dict[str, str]] = []
    seen_keys = set()
    for q in triad:
        ans = (q.get("provided_answer") or "").strip()
        if not ans or len(ans) < 6:
            continue
        low = ans.lower()
        if any(ok in low for ok in ("sem pendência", "sem pendencias", "tudo ok", "nenhuma pendência", "tudo certo", "sem novidades")):
            continue
        qid = str(q.get("id") or "")
        qlabel = str(q.get("label") or "")
        matched = False
        for kw, title, urg in _JAM_GEYSA_RULES:
            if kw in low:
                key = (qid, title)
                if key not in seen_keys:
                    seen_keys.add(key)
                    found.append({
                        "id": f"fb_{len(found)+1}",
                        "question_id": qid,
                        "question_label": qlabel[:160],
                        "title": f"{title} ({qlabel[:40]})" if qlabel else title,
                        "excerpt": ans[:4000],
                        "owner": "jam_geysa",
                        "reason": f"Questionamento/demanda detectada ('{kw}') — competência Administrativa/Diretoria",
                        "urgency": urg,
                    })
                matched = True
                break
        if matched:
            continue
        for kw, title, urg in _FAUZER_RULES:
            if kw in low:
                key = (qid, title)
                if key not in seen_keys:
                    seen_keys.add(key)
                    found.append({
                        "id": f"fb_{len(found)+1}",
                        "question_id": qid,
                        "question_label": qlabel[:160],
                        "title": f"{title} ({qlabel[:40]})" if qlabel else title,
                        "excerpt": ans[:4000],
                        "owner": "fauzer",
                        "reason": f"Questionamento/demanda detectada ('{kw}') — competência Sistemas/Marketing/Processos",
                        "urgency": urg,
                    })
                matched = True
                break
        if not matched and "?" in ans:
            key = (qid, "questionamento_aberto")
            if key not in seen_keys:
                seen_keys.add(key)
                found.append({
                    "id": f"fb_{len(found)+1}",
                    "question_id": qid,
                    "question_label": qlabel[:160],
                    "title": f"Questionamento aberto ({qlabel[:40]})" if qlabel else "Questionamento aberto do colaborador",
                    "excerpt": ans[:4000],
                    "owner": "jam_geysa",
                    "reason": "Pergunta/questionamento explícito identificado na resposta",
                    "urgency": "media",
                })
    return found


def extract_cycle_ai_demands(cycle_id: int) -> Dict[str, Any]:
    """Agrega todas as demandas detectadas pela IA no ciclo por destinatário."""
    from database import db
    from services.employee_reports_service import _is_pg

    grouped: Dict[str, List[Dict[str, Any]]] = {
        "jam_geysa": [],
        "fauzer": [],
        "compartilhada": [],
        "all": [],
    }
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
        demands = normalize_detected_demands(ev.get("detected_demands"))
        emp_key = d.get("employee_key") or ""
        emp_name = d.get("employee_name") or emp_key.capitalize()
        role_title = d.get("role_title") or ""
        for dm in demands:
            entry = {
                **dm,
                "employee_key": emp_key,
                "employee_name": emp_name,
                "role_title": role_title,
            }
            grouped[dm["owner"]].append(entry)
            grouped["all"].append(entry)
    return grouped


def update_detected_demand_owner(cycle_id: int, employee_key: str, demand_id: str, new_owner: str) -> bool:
    """Reclassifica manualmente o destinatário de uma demanda detectada pela IA."""
    if new_owner not in VALID_OWNERS:
        raise ValueError("Destinatário inválido.")
    from database import db
    from services.employee_reports_service import _is_pg, get_brasilia_now

    with db() as conn:
        pg = _is_pg(conn)
        ph = "%s" if pg else "?"
        row = conn.execute(
            f"SELECT evaluation_json FROM maj_employee_reports WHERE cycle_id = {ph} AND employee_key = {ph} LIMIT 1",
            (cycle_id, employee_key),
        ).fetchone()
        if not row:
            return False
        raw_eval = dict(row).get("evaluation_json") or "{}"
        ev = json.loads(raw_eval) if isinstance(raw_eval, str) else (raw_eval or {})
        demands = normalize_detected_demands(ev.get("detected_demands"))
        changed = False
        for dm in demands:
            if dm["id"] == demand_id:
                dm["owner"] = new_owner
                changed = True
                break
        if not changed:
            return False
        ev["detected_demands"] = demands
        conn.execute(
            f"UPDATE maj_employee_reports SET evaluation_json = {ph}, updated_at = {ph} WHERE cycle_id = {ph} AND employee_key = {ph}",
            (json.dumps(ev, ensure_ascii=False), get_brasilia_now(), cycle_id, employee_key),
        )
        conn.commit()
    return True


def reextract_cycle_ai_demands(cycle_id: int) -> Dict[str, Any]:
    """Re-extrai e enriquece na íntegra os questionamentos/demandas a partir das respostas salvas no ciclo."""
    from database import db
    from services.employee_reports_service import _is_pg, get_brasilia_now
    from services.employee_alignment_service import get_employee_evaluation_data

    updated_reports = 0
    total_demands = 0
    now = get_brasilia_now()

    with db() as conn:
        pg = _is_pg(conn)
        ph = "%s" if pg else "?"
        rows = conn.execute(
            f"SELECT employee_key, employee_name, evaluation_json FROM maj_employee_reports WHERE cycle_id = {ph}",
            (cycle_id,),
        ).fetchall()

        for r in rows:
            d = dict(r)
            emp_key = d.get("employee_key") or ""
            emp_name = d.get("employee_name") or emp_key.capitalize()
            raw_eval = d.get("evaluation_json") or "{}"
            try:
                ev = json.loads(raw_eval) if isinstance(raw_eval, str) else (raw_eval or {})
            except Exception:
                ev = {}

            eval_data = get_employee_evaluation_data(cycle_id, emp_key)
            triad = eval_data.get("triad_questions", [])
            if not triad:
                continue

            existing = normalize_detected_demands(ev.get("detected_demands"), triad=triad)
            covered_qids = {dm["question_id"] for dm in existing if dm.get("question_id")}
            covered_excerpts = {dm["excerpt"].strip().lower() for dm in existing if dm.get("excerpt")}

            fallback_items = fallback_extract_demands_from_triad(triad, emp_name)
            for fb in fallback_items:
                qid = fb.get("question_id", "")
                ex_low = fb.get("excerpt", "").strip().lower()
                if (qid and qid in covered_qids) or (ex_low and ex_low in covered_excerpts):
                    continue
                existing.append(fb)
                if qid:
                    covered_qids.add(qid)
                if ex_low:
                    covered_excerpts.add(ex_low)

            ev["detected_demands"] = existing
            total_demands += len(existing)
            conn.execute(
                f"UPDATE maj_employee_reports SET evaluation_json = {ph}, updated_at = {ph} WHERE cycle_id = {ph} AND employee_key = {ph}",
                (json.dumps(ev, ensure_ascii=False), now, cycle_id, emp_key),
            )
            updated_reports += 1
        conn.commit()

    return {"updated_reports": updated_reports, "total_demands": total_demands}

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
        "EXTRAÇÃO E ROTEAMENTO DE DEMANDAS (OBRIGATÓRIO):\n"
        "Leia todas as respostas fornecidas pelo colaborador e extraia cada demanda, bloqueio, pendência ou solicitação.\n"
        "Classifique o campo 'owner' usando estritamente esta matriz:\n"
        "- 'jam_geysa': Administrativo, Fiscal, CNPJ, Nota Fiscal, Financeiro, Pagamentos, RH, Compras, Fornecedores, Estoque físico, Logística/Fretes, Oficina.\n"
        "- 'fauzer': Marketing, Tráfego Pago, Sistemas M-One, Automações, Catálogos (/outlet, /atacado, /show-room), IA, BotConversa.\n"
        "- 'compartilhada': Quando exigir ação conjunta de Diretoria Administrativa e Marketing/Sistemas.\n"
        "Inclua no JSON o campo \"detected_demands\": [{\"id\": \"d1\", \"title\": \"Título curto\", "
        "\"excerpt\": \"Trecho resumido da resposta\", \"owner\": \"jam_geysa\", "
        "\"reason\": \"Motivo do direcionamento\", \"urgency\": \"alta|media|normal\"}]."
    )


def normalize_detected_demands(raw_list: Any) -> List[Dict[str, str]]:
    """Normaliza lista de demandas extraídas pela IA."""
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
        out.append({
            "id": did,
            "title": title[:160],
            "excerpt": str(item.get("excerpt") or "").strip()[:320],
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
    ("aguardando", "Item aguardando liberação administrativa", "media"),
    ("falta", "Falta de recurso/documento/item", "media"),
    ("faltando", "Item faltante reportado pelo colaborador", "alta"),
    ("pagamento", "Demanda financeira / pagamento", "media"),
    ("boleto", "Demanda financeira / boleto", "media"),
    ("fornecedor", "Alinhamento com fornecedor", "media"),
    ("estoque", "Demanda de estoque físico", "media"),
    ("oficina", "Demanda operacional de oficina", "media"),
    ("frete", "Demanda logística / frete", "media"),
)

_FAUZER_RULES = (
    ("não sei", "Dúvida de processo / treinamento operacional", "media"),
    ("nao sei", "Dúvida de processo / treinamento operacional", "media"),
    ("mercado pago", "Alinhamento de piloto / integração Mercado Pago", "media"),
    ("m-one", "Ajuste ou dúvida no sistema M-One", "media"),
    ("sistema", "Demanda de sistema / ferramenta", "media"),
    ("bling", "Integração / rotina no Bling ERP", "media"),
    ("tráfego", "Demanda de marketing / tráfego pago", "media"),
    ("catálogo", "Ajuste em catálogo online", "normal"),
    ("erro", "Relato de erro técnico / sistema", "alta"),
)


def fallback_extract_demands_from_triad(triad: List[Dict[str, Any]], emp_name: str) -> List[Dict[str, str]]:
    """Extrator determinístico de contingência caso a API do Gemini esteja indisponível (503)."""
    found: List[Dict[str, str]] = []
    seen_titles = set()
    for q in triad:
        ans = (q.get("provided_answer") or "").strip()
        if not ans or len(ans) < 6:
            continue
        low = ans.lower()
        if any(ok in low for ok in ("sem pendência", "sem pendencias", "tudo ok", "nenhuma pendência")):
            continue
        matched = False
        for kw, title, urg in _JAM_GEYSA_RULES:
            if kw in low and title not in seen_titles:
                seen_titles.add(title)
                found.append({
                    "id": f"fb_{len(found)+1}",
                    "title": f"{title} ({q.get('label', '')[:40]})",
                    "excerpt": ans[:260],
                    "owner": "jam_geysa",
                    "reason": f"Detectado por contingência ('{kw}') — competência Administrativa/Diretoria",
                    "urgency": urg,
                })
                matched = True
                break
        if matched:
            continue
        for kw, title, urg in _FAUZER_RULES:
            if kw in low and title not in seen_titles:
                seen_titles.add(title)
                found.append({
                    "id": f"fb_{len(found)+1}",
                    "title": f"{title} ({q.get('label', '')[:40]})",
                    "excerpt": ans[:260],
                    "owner": "fauzer",
                    "reason": f"Detectado por contingência ('{kw}') — competência Sistemas/Marketing/Processos",
                    "urgency": urg,
                })
                break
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

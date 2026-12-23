"""
M-One Alignment Demand Filter Service (services/alignment_demand_filter_service.py)
Agrega as marcações de Direcionamento da Diretoria (Registrado pela Gerência,
Demanda Jam, Demanda Geysa, Demanda Fauzer) por ciclo para filtragem na tela
e geração de relatório ultra-objetivo para WhatsApp.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List

from database import db
from services.employee_report_dispatch_service import normalize_question_actions
from services.employee_reports_data import get_reporting_employee_meta


def _is_pg(conn) -> bool:
    return hasattr(conn, "conn") or type(conn).__name__ == "PGConnWrapper"


def get_cycle_demand_filters_summary(cycle_id: int) -> Dict[str, Any]:
    """Retorna contadores, tags por colaborador e lista objetiva de demandas por gestor no ciclo."""
    items_by_tag: Dict[str, List[Dict[str, str]]] = {
        "acknowledged": [],
        "jam": [],
        "geysa": [],
        "fauzer": [],
    }
    employee_tags: Dict[str, List[str]] = {}

    with db() as conn:
        sql = (
            "SELECT employee_key, director_comments_json FROM maj_employee_reports WHERE cycle_id = %s"
            if _is_pg(conn)
            else "SELECT employee_key, director_comments_json FROM maj_employee_reports WHERE cycle_id = ?"
        )
        rows = conn.execute(sql, (cycle_id,)).fetchall()

    for r in rows:
        d = dict(r)
        emp_key = (d.get("employee_key") or "").strip()
        if not emp_key:
            continue

        raw_str = d.get("director_comments_json") or "{}"
        try:
            raw_comments = json.loads(raw_str) if isinstance(raw_str, str) else (raw_str or {})
        except Exception:
            raw_comments = {}
        if not isinstance(raw_comments, dict):
            continue

        meta = get_reporting_employee_meta(emp_key) or {}
        emp_name = (meta.get("name") or emp_key).strip()
        questions_map = {str(q.get("id")): (q.get("label") or f"Pergunta {q.get('id')}") for q in (meta.get("questions") or [])}

        emp_tag_set = set()
        for q_id, raw_val in raw_comments.items():
            act = normalize_question_actions(raw_val)
            q_label = questions_map.get(str(q_id), f"Pergunta {q_id}")

            if act.get("acknowledged"):
                emp_tag_set.add("acknowledged")
                items_by_tag["acknowledged"].append({
                    "employee_key": emp_key,
                    "employee_name": emp_name,
                    "question_label": q_label,
                    "text": (act.get("employee_feedback") or "").strip() or "Registrado pela Gerência",
                })

            jam_txt = (act.get("demand_jam") or "").strip()
            if jam_txt or act.get("has_jam"):
                emp_tag_set.add("jam")
                items_by_tag["jam"].append({
                    "employee_key": emp_key,
                    "employee_name": emp_name,
                    "question_label": q_label,
                    "text": jam_txt or "(Demanda marcada sem texto)",
                })

            geysa_txt = (act.get("demand_geysa") or "").strip()
            if geysa_txt or act.get("has_geysa"):
                emp_tag_set.add("geysa")
                items_by_tag["geysa"].append({
                    "employee_key": emp_key,
                    "employee_name": emp_name,
                    "question_label": q_label,
                    "text": geysa_txt or "(Demanda marcada sem texto)",
                })

            fauzer_txt = (act.get("demand_fauzer") or "").strip()
            if fauzer_txt or act.get("has_fauzer"):
                emp_tag_set.add("fauzer")
                items_by_tag["fauzer"].append({
                    "employee_key": emp_key,
                    "employee_name": emp_name,
                    "question_label": q_label,
                    "text": fauzer_txt or "(Demanda marcada sem texto)",
                })

        if emp_tag_set:
            employee_tags[emp_key] = sorted(emp_tag_set)

    for tag in items_by_tag:
        items_by_tag[tag].sort(key=lambda x: (x["employee_name"].lower(), x["question_label"].lower()))

    return {
        "cycle_id": int(cycle_id),
        "counts": {
            "acknowledged": len(items_by_tag["acknowledged"]),
            "jam": len(items_by_tag["jam"]),
            "geysa": len(items_by_tag["geysa"]),
            "fauzer": len(items_by_tag["fauzer"]),
        },
        "employee_tags": employee_tags,
        "items_by_tag": items_by_tag,
    }

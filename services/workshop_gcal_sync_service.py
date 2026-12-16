"""
M-One Workshop Google Calendar Sync Service (services/workshop_gcal_sync_service.py)
Importa agendamentos da agenda compartilhada 'MAJ | Oficina' para workshop_schedules
de forma idempotente (por gcal_event_id), sem duplicar nem resetar dados da oficina.
"""

from __future__ import annotations

import logging
import re
from typing import Any, Dict, List

from database import db
from services.workshop_access_service import ensure_workshop_schema, exec_sql, is_pg

logger = logging.getLogger(__name__)


def _infer_service_type(summary: str, description: str) -> str:
    txt = f"{summary} {description}".lower()
    if any(k in txt for k in ("troca de pneu", "freio", "avaliação", "avaliacao", "manuten", "reparo", "conserto")):
        return "manutencao"
    if any(k in txt for k in ("revisão", "revisao")):
        return "revisao"
    return "montagem"


def _extract_field(description: str, labels: tuple[str, ...]) -> str:
    for line in (description or "").splitlines():
        clean = line.strip()
        low = clean.lower()
        for lbl in labels:
            if low.startswith(lbl.lower()):
                return clean[len(lbl):].strip(" :-")
    return ""


def _parse_gcal_event(ev: Dict[str, Any]) -> Dict[str, Any]:
    summary = (ev.get("summary") or "").strip()
    description = (ev.get("description") or "").strip()
    start_obj = ev.get("start") or {}
    raw_start = start_obj.get("dateTime") or start_obj.get("date") or ""
    sched_date = raw_start[:10] if len(raw_start) >= 10 else ""
    time_hint = raw_start[11:16] if len(raw_start) >= 16 else ""

    customer = _extract_field(description, ("Cliente:",))
    if not customer:
        customer = summary or "Cliente Agenda Bot"

    phone = _extract_field(description, ("WhatsApp:", "Telefone:", "Fone:"))
    vehicle = _extract_field(description, ("Veículo:", "Veiculo:", "Modelo:"))
    if not vehicle:
        parts = [p.strip() for p in re.split(r"[—–-]+", summary) if p.strip()]
        vehicle = parts[-1] if parts else (summary or "A confirmar")

    service_type = _infer_service_type(summary, description)
    note_lines = [f"[Agenda MAJ | Oficina • {time_hint}] {summary}".strip()]
    if description:
        note_lines.append(description)
    notes = "\n".join(note_lines)

    return {
        "gcal_event_id": str(ev.get("id") or "").strip(),
        "service_type": service_type,
        "customer_name": customer,
        "customer_phone": phone,
        "vehicle_model": vehicle.upper()[:80],
        "scheduled_assembly_date": sched_date,
        "scheduled_delivery_date": sched_date,
        "notes": notes,
        "created_by": ((ev.get("creator") or {}).get("email") or "gcal_bot"),
    }


def import_gcal_events_to_workshop(events: List[Dict[str, Any]]) -> Dict[str, int]:
    """Sincroniza lista de eventos do Google Calendar para workshop_schedules sem duplicar."""
    inserted = 0
    updated = 0
    skipped = 0

    with db() as conn:
        ensure_workshop_schema(conn)
        for ev in events:
            if (ev.get("status") or "").lower() == "cancelled":
                skipped += 1
                continue
            parsed = _parse_gcal_event(ev)
            gid = parsed["gcal_event_id"]
            if not gid or not parsed["scheduled_assembly_date"]:
                skipped += 1
                continue

            existing = exec_sql(
                conn,
                "SELECT id, status FROM workshop_schedules WHERE gcal_event_id = ? LIMIT 1",
                (gid,),
            ).fetchone()

            if existing:
                eid = existing["id"] if isinstance(existing, dict) else existing[0]
                exec_sql(
                    conn,
                    """
                    UPDATE workshop_schedules
                    SET customer_name = ?, customer_phone = ?, vehicle_model = ?,
                        service_type = ?, scheduled_assembly_date = ?, scheduled_delivery_date = ?,
                        notes = ?, updated_at = CURRENT_TIMESTAMP
                    WHERE id = ?
                    """,
                    (
                        parsed["customer_name"],
                        parsed["customer_phone"],
                        parsed["vehicle_model"],
                        parsed["service_type"],
                        parsed["scheduled_assembly_date"],
                        parsed["scheduled_delivery_date"],
                        parsed["notes"],
                        eid,
                    ),
                )
                updated += 1
            else:
                exec_sql(
                    conn,
                    """
                    INSERT INTO workshop_schedules (
                        service_type, customer_name, customer_phone, order_number,
                        vehicle_model, chassis, seller_username, seller_name,
                        employee_id, scheduled_assembly_date, scheduled_delivery_date,
                        status, notes, created_by, gcal_event_id
                    ) VALUES (?, ?, ?, '', ?, '', 'gcal_bot', 'Agenda Bot (GCal)', NULL, ?, ?, 'agendada', ?, ?, ?)
                    """,
                    (
                        parsed["service_type"],
                        parsed["customer_name"],
                        parsed["customer_phone"],
                        parsed["vehicle_model"],
                        parsed["scheduled_assembly_date"],
                        parsed["scheduled_delivery_date"],
                        parsed["notes"],
                        parsed["created_by"],
                        gid,
                    ),
                )
                inserted += 1
        conn.commit()
    return {"inserted": inserted, "updated": updated, "skipped": skipped}

"""
M-One Workshop Photo Check Service (services/workshop_photo_check_service.py)
Checklist fotográfico obrigatório (7 ângulos) para Montagem e Recebimento de Manutenção,
com armazenamento persistente no PostgreSQL e validação de magic bytes.
"""

from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from database import db
from services.workshop_access_service import exec_sql, get_user_workshop_level, is_pg, row_to_dict

logger = logging.getLogger(__name__)
_photo_schema_ensured = False

CHECK_PHOTO_SLOTS: List[Dict[str, str]] = [
    {"key": "front", "label": "1. Frente", "ref_url": "/static/img/workshop-check-ref/front.jpeg"},
    {"key": "right_side", "label": "2. Lateral Direita", "ref_url": "/static/img/workshop-check-ref/right_side.jpeg"},
    {"key": "left_side", "label": "3. Lateral Esquerda", "ref_url": "/static/img/workshop-check-ref/left_side.jpeg"},
    {"key": "rear", "label": "4. Traseira", "ref_url": "/static/img/workshop-check-ref/rear.jpeg"},
    {"key": "dashboard_on", "label": "5. Painel Ligado", "ref_url": "/static/img/workshop-check-ref/dashboard_on.jpeg"},
    {"key": "charger", "label": "6. Carregador", "ref_url": "/static/img/workshop-check-ref/charger.jpeg"},
    {"key": "manual_checklist", "label": "7. Checklist Manual", "ref_url": "/static/img/workshop-check-ref/manual_checklist.jpeg"},
]
VALID_PHOTO_SLOTS = {s["key"] for s in CHECK_PHOTO_SLOTS}
REQUIRED_PHOTO_COUNT = len(CHECK_PHOTO_SLOTS)


def ensure_photo_check_schema(conn) -> None:
    """Garante a existência da tabela workshop_schedule_photos."""
    global _photo_schema_ensured
    if _photo_schema_ensured:
        return
    pg = is_pg(conn)
    sql = """
    CREATE TABLE IF NOT EXISTS workshop_schedule_photos (
        id SERIAL PRIMARY KEY,
        schedule_id INTEGER NOT NULL,
        photo_slot VARCHAR(40) NOT NULL,
        image_url TEXT NOT NULL,
        uploaded_by_username VARCHAR(80) NOT NULL,
        uploaded_by_name VARCHAR(120),
        uploaded_at TIMESTAMP WITHOUT TIME ZONE DEFAULT CURRENT_TIMESTAMP,
        UNIQUE(schedule_id, photo_slot)
    );
    """ if pg else """
    CREATE TABLE IF NOT EXISTS workshop_schedule_photos (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        schedule_id INTEGER NOT NULL,
        photo_slot TEXT NOT NULL,
        image_url TEXT NOT NULL,
        uploaded_by_username TEXT NOT NULL,
        uploaded_by_name TEXT,
        uploaded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        UNIQUE(schedule_id, photo_slot)
    );
    """
    conn.execute(sql)
    conn.commit()
    _photo_schema_ensured = True


def can_user_view_check_photo(user: Optional[Dict[str, Any]]) -> bool:
    """Retorna True se o usuário pode visualizar fotos do checklist (edição ou somente consulta)."""
    if not user:
        return False
    from routes.helpers import user_has_permission
    return bool(
        user_has_permission(user, "workshop_photo_check")
        or user_has_permission(user, "workshop_photo_view")
    )


def can_user_upload_check_photo(user: Optional[Dict[str, Any]], schedule_row: Dict[str, Any]) -> bool:
    """Mecânico e Gerência podem fotografar qualquer pedido; Vendedor pode fotografar recebimento de Manutenção ou seu pedido."""
    if not user:
        return False
    from routes.helpers import user_has_permission
    if not user_has_permission(user, "workshop_photo_check"):
        return False
    lvl = get_user_workshop_level(user)
    if lvl in ("manager", "mechanic"):
        return True
    if lvl == "seller":
        uname = (user.get("username") or "").strip().lower()
        is_owner = (schedule_row.get("seller_username") or "").strip().lower() == uname
        is_maint = (schedule_row.get("service_type") or "").strip().lower() == "manutencao"
        return is_owner or is_maint
    return False


def get_photos_map_for_schedules(schedule_ids: List[int]) -> Dict[int, Dict[str, Dict[str, Any]]]:
    """Busca em lote as fotos de múltiplos agendamentos (schedule_id -> {slot: info})."""
    if not schedule_ids:
        return {}
    result: Dict[int, Dict[str, Dict[str, Any]]] = {int(sid): {} for sid in schedule_ids}
    with db() as conn:
        ensure_photo_check_schema(conn)
        ph = ",".join(["%s" if is_pg(conn) else "?"] * len(schedule_ids))
        rows = conn.execute(
            f"SELECT * FROM workshop_schedule_photos WHERE schedule_id IN ({ph})",
            tuple(int(s) for s in schedule_ids),
        ).fetchall()
        for r in rows:
            d = row_to_dict(r)
            sid = int(d["schedule_id"])
            at_val = d.get("uploaded_at")
            if hasattr(at_val, "isoformat"):
                at_val = at_val.isoformat(timespec="seconds")
            result.setdefault(sid, {})[d["photo_slot"]] = {
                "id": d.get("id"),
                "photo_slot": d["photo_slot"],
                "image_url": d.get("image_url"),
                "uploaded_by_username": d.get("uploaded_by_username"),
                "uploaded_by_name": d.get("uploaded_by_name") or d.get("uploaded_by_username"),
                "uploaded_at": str(at_val or ""),
            }
    return result


def get_schedule_photos_detail(schedule_id: int) -> Dict[str, Any]:
    """Retorna os 7 slots com foto enviada (se houver) e foto-guia de referência."""
    pmap = get_photos_map_for_schedules([schedule_id]).get(int(schedule_id), {})
    slots = []
    for s in CHECK_PHOTO_SLOTS:
        uploaded = pmap.get(s["key"])
        slots.append({
            **s,
            "uploaded": uploaded,
        })
    uploaded_count = sum(1 for s in slots if s["uploaded"])
    return {
        "schedule_id": int(schedule_id),
        "slots": slots,
        "uploaded_count": uploaded_count,
        "required_count": REQUIRED_PHOTO_COUNT,
        "is_complete": uploaded_count >= REQUIRED_PHOTO_COUNT,
    }


def save_check_photo(schedule_id: int, slot: str, file_obj, user: Dict[str, Any]) -> Dict[str, Any]:
    """Valida magic bytes, otimiza para WebP, persiste no PostgreSQL e vincula ao slot do agendamento."""
    if slot not in VALID_PHOTO_SLOTS:
        raise ValueError("Ângulo de foto inválido.")

    from services.upload_security_service import validate_file_storage
    ok, err_msg = validate_file_storage(file_obj, {"image"}, max_mb=15)
    if not ok:
        raise ValueError(err_msg)

    with db() as conn:
        ensure_photo_check_schema(conn)
        row = exec_sql(conn, "SELECT * FROM workshop_schedules WHERE id = ?", (schedule_id,)).fetchone()
        if not row:
            raise ValueError("Agendamento não encontrado.")
        sched = row_to_dict(row)
        if not can_user_upload_check_photo(user, sched):
            raise PermissionError("Você não tem permissão para enviar fotos neste agendamento.")

    # Otimiza em WebP e persiste no banco (media_storage_service)
    base_dir = Path(__file__).resolve().parent.parent / "static" / "uploads" / "workshop_check"
    base_dir.mkdir(parents=True, exist_ok=True)
    from services.image_optimizer_service import optimize_uploaded_file
    from services.media_storage_service import save_media_bytes

    saved_webp = optimize_uploaded_file(file_obj, base_dir, filename_prefix=f"ws{schedule_id}_{slot}")
    raw_bytes = (base_dir / saved_webp).read_bytes()
    image_url = save_media_bytes(saved_webp, raw_bytes, "image/webp")

    uname = (user.get("username") or "").strip().lower()
    full_name = (user.get("name") or uname).strip()
    now_iso = datetime.now().isoformat(timespec="seconds")

    with db() as conn:
        ensure_photo_check_schema(conn)
        if is_pg(conn):
            conn.execute(
                """
                INSERT INTO workshop_schedule_photos (schedule_id, photo_slot, image_url, uploaded_by_username, uploaded_by_name, uploaded_at)
                VALUES (%s, %s, %s, %s, %s, %s)
                ON CONFLICT (schedule_id, photo_slot) DO UPDATE SET
                    image_url = EXCLUDED.image_url,
                    uploaded_by_username = EXCLUDED.uploaded_by_username,
                    uploaded_by_name = EXCLUDED.uploaded_by_name,
                    uploaded_at = EXCLUDED.uploaded_at
                """,
                (schedule_id, slot, image_url, uname, full_name, now_iso),
            )
        else:
            conn.execute(
                """
                INSERT OR REPLACE INTO workshop_schedule_photos (schedule_id, photo_slot, image_url, uploaded_by_username, uploaded_by_name, uploaded_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (schedule_id, slot, image_url, uname, full_name, now_iso),
            )
        conn.commit()
    return get_schedule_photos_detail(schedule_id)


def delete_check_photo(schedule_id: int, slot: str, user: Dict[str, Any]) -> Dict[str, Any]:
    """Remove foto de um slot específico (permitido a quem pode enviar fotos no agendamento)."""
    if slot not in VALID_PHOTO_SLOTS:
        raise ValueError("Ângulo de foto inválido.")
    with db() as conn:
        ensure_photo_check_schema(conn)
        row = exec_sql(conn, "SELECT * FROM workshop_schedules WHERE id = ?", (schedule_id,)).fetchone()
        if not row:
            raise ValueError("Agendamento não encontrado.")
        if not can_user_upload_check_photo(user, row_to_dict(row)):
            raise PermissionError("Sem permissão para remover fotos deste agendamento.")
        exec_sql(conn, "DELETE FROM workshop_schedule_photos WHERE schedule_id = ? AND photo_slot = ?", (schedule_id, slot))
        conn.commit()
    return get_schedule_photos_detail(schedule_id)


def complete_schedule_check(schedule_id: int, user: Dict[str, Any], force_without_photos: bool = False) -> Dict[str, Any]:
    """Conclui o agendamento exigindo as 7/7 fotos (exceção opcional apenas para Gerência)."""
    lvl = get_user_workshop_level(user)
    if lvl == "viewer":
        raise PermissionError("Seu nível na oficina é apenas de consulta.")

    detail = get_schedule_photos_detail(schedule_id)
    if not detail["is_complete"]:
        if lvl != "manager" or not force_without_photos:
            raise ValueError(f"Obrigatório enviar todas as {REQUIRED_PHOTO_COUNT} fotos do checklist antes de concluir ({detail['uploaded_count']}/{REQUIRED_PHOTO_COUNT}).")

    now_iso = datetime.now().isoformat(timespec="seconds")
    with db() as conn:
        row = exec_sql(conn, "SELECT * FROM workshop_schedules WHERE id = ?", (schedule_id,)).fetchone()
        if not row:
            raise ValueError("Agendamento não encontrado.")
        exec_sql(
            conn,
            "UPDATE workshop_schedules SET status = 'concluida', completed_at = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (now_iso, schedule_id),
        )
        conn.commit()
    return detail


def attach_photo_check_metadata(row_dict: Dict[str, Any], user: Optional[Dict[str, Any]], photos_map: Optional[Dict[int, Dict[str, Any]]] = None) -> Dict[str, Any]:
    """Anexa contadores do checklist fotográfico e permissão de envio ao dicionário do agendamento."""
    sid = int(row_dict["id"])
    slot_map = photos_map.get(sid, {}) if photos_map is not None else get_photos_map_for_schedules([sid]).get(sid, {})
    row_dict["photo_count"] = len(slot_map)
    row_dict["photo_required_total"] = REQUIRED_PHOTO_COUNT
    row_dict["photo_complete"] = len(slot_map) >= REQUIRED_PHOTO_COUNT
    row_dict["can_photo_check"] = can_user_upload_check_photo(user, row_dict)
    row_dict["can_photo_view"] = can_user_view_check_photo(user)
    return row_dict


def enforce_photo_check_on_conclude(schedule_id: int, user: Dict[str, Any], force_without_photos: bool = False) -> None:
    """Exige as 7 fotos ao concluir agendamento quando o recurso de Checklist por Foto está ativo para o usuário."""
    from routes.helpers import user_has_permission
    if not user_has_permission(user, "workshop_photo_check"):
        return
    lvl = get_user_workshop_level(user)
    detail = get_schedule_photos_detail(schedule_id)
    if not detail["is_complete"]:
        if lvl != "manager" or not force_without_photos:
            raise ValueError(f"Envie todas as {REQUIRED_PHOTO_COUNT} fotos obrigatórias do checklist antes de concluir ({detail['uploaded_count']}/{REQUIRED_PHOTO_COUNT}).")

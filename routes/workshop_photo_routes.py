"""
M-One Workshop Photo Check Routes (routes/workshop_photo_routes.py)
Endpoints do Checklist Fotográfico (7 ângulos obrigatórios) em Beta Restrito (workshop_photo_check).
"""

from __future__ import annotations

import logging
from flask import Blueprint, jsonify, request
from routes.helpers import audit, current_user, login_required, user_has_permission
from services.workshop_photo_check_service import (
    complete_schedule_check,
    delete_check_photo,
    get_schedule_photos_detail,
    save_check_photo,
)

logger = logging.getLogger(__name__)
workshop_photo_bp = Blueprint("workshop_photo", __name__)


def _deny():
    return jsonify({"status": "error", "message": "Acesso restrito ao Beta de Checklist por Foto."}), 403


def _has_view_access(me) -> bool:
    return bool(
        me
        and user_has_permission(me, "workshop_schedule")
        and (user_has_permission(me, "workshop_photo_check") or user_has_permission(me, "workshop_photo_view"))
    )


def _has_write_access(me) -> bool:
    return bool(me and user_has_permission(me, "workshop_schedule") and user_has_permission(me, "workshop_photo_check"))


@workshop_photo_bp.route("/api/agenda-montagens/<int:item_id>/photos", methods=["GET"])
@login_required
def api_get_schedule_photos(item_id: int):
    me = current_user()
    if not _has_view_access(me):
        return _deny()
    try:
        detail = get_schedule_photos_detail(item_id)
        return jsonify({"status": "success", **detail})
    except Exception as ex:
        logger.error("Erro ao listar fotos do agendamento #%s: %s", item_id, ex, exc_info=True)
        return jsonify({"status": "error", "message": "Erro ao carregar fotos do checklist."}), 500


@workshop_photo_bp.route("/api/agenda-montagens/<int:item_id>/photos/<slot>", methods=["POST"])
@login_required
def api_upload_schedule_photo(item_id: int, slot: str):
    me = current_user()
    if not _has_write_access(me):
        return _deny()
    file_obj = request.files.get("photo") or request.files.get("file")
    if not file_obj:
        return jsonify({"status": "error", "message": "Nenhuma imagem enviada."}), 400
    try:
        detail = save_check_photo(item_id, slot, file_obj, me)
        audit("workshop_photo_upload", f"schedule_id={item_id}; slot={slot}; count={detail['uploaded_count']}/7")
        return jsonify({"status": "success", **detail})
    except PermissionError as err:
        return jsonify({"status": "error", "message": str(err)}), 403
    except ValueError as err:
        return jsonify({"status": "error", "message": str(err)}), 400
    except Exception as ex:
        logger.error("Erro ao salvar foto %s do agendamento #%s: %s", slot, item_id, ex, exc_info=True)
        return jsonify({"status": "error", "message": "Erro interno ao salvar foto."}), 500


@workshop_photo_bp.route("/api/agenda-montagens/<int:item_id>/photos/<slot>", methods=["DELETE"])
@login_required
def api_delete_schedule_photo(item_id: int, slot: str):
    me = current_user()
    if not _has_write_access(me):
        return _deny()
    try:
        detail = delete_check_photo(item_id, slot, me)
        audit("workshop_photo_delete", f"schedule_id={item_id}; slot={slot}")
        return jsonify({"status": "success", **detail})
    except PermissionError as err:
        return jsonify({"status": "error", "message": str(err)}), 403
    except ValueError as err:
        return jsonify({"status": "error", "message": str(err)}), 400
    except Exception as ex:
        logger.error("Erro ao remover foto %s do agendamento #%s: %s", slot, item_id, ex, exc_info=True)
        return jsonify({"status": "error", "message": "Erro ao remover foto."}), 500


@workshop_photo_bp.route("/api/agenda-montagens/<int:item_id>/complete-check", methods=["POST"])
@login_required
def api_complete_schedule_check(item_id: int):
    me = current_user()
    if not _has_write_access(me):
        return _deny()
    payload = request.get_json(silent=True) or {}
    force = bool(payload.get("force_without_photos"))
    try:
        detail = complete_schedule_check(item_id, me, force_without_photos=force)
        audit("workshop_photo_complete", f"schedule_id={item_id}; photos={detail['uploaded_count']}/7; force={force}")
        return jsonify({"status": "success", **detail})
    except PermissionError as err:
        return jsonify({"status": "error", "message": str(err)}), 403
    except ValueError as err:
        return jsonify({"status": "error", "message": str(err)}), 400
    except Exception as ex:
        logger.error("Erro ao concluir check #%s: %s", item_id, ex, exc_info=True)
        return jsonify({"status": "error", "message": "Erro ao concluir checklist."}), 500

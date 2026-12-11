"""
M-One LGPD Offboarding Routes (routes/lgpd_offboarding_routes.py)
Endpoints protegidos por Beta Restrito (users_lgpd_offboarding) para pré-diagnóstico,
execução de desligamento LGPD e consulta/exportação do Relatório Situacional.
"""

from __future__ import annotations

import logging
from flask import Blueprint, jsonify, request
from routes.helpers import audit, current_user, login_required, user_has_permission
from services.lgpd_offboarding_service import (
    execute_offboarding,
    get_offboarding_report,
    list_offboarding_reports,
    preview_offboarding,
)

logger = logging.getLogger(__name__)
lgpd_offboarding_bp = Blueprint("lgpd_offboarding", __name__)


def _deny():
    return jsonify({"status": "error", "message": "Acesso restrito ao Beta de Desligamento LGPD."}), 403


@lgpd_offboarding_bp.route("/api/users/<int:uid>/offboarding/preview", methods=["GET"])
@login_required
def api_offboarding_preview(uid: int):
    """Retorna pré-scan de vínculos, PII em texto livre e candidatos para transferência."""
    me = current_user()
    if not user_has_permission(me, "users_lgpd_offboarding"):
        return _deny()
    try:
        data = preview_offboarding(uid)
        return jsonify({"status": "success", **data})
    except ValueError as err:
        return jsonify({"status": "error", "message": str(err)}), 404
    except Exception as ex:
        logger.error("Erro no preview de offboarding LGPD: %s", ex, exc_info=True)
        return jsonify({"status": "error", "message": "Erro ao executar varredura LGPD."}), 500


@lgpd_offboarding_bp.route("/api/users/<int:uid>/offboarding/execute", methods=["POST"])
@login_required
def api_offboarding_execute(uid: int):
    """Executa o desligamento híbrido LGPD e grava o Relatório Situacional."""
    me = current_user()
    if not user_has_permission(me, "users_lgpd_offboarding"):
        return _deny()
    payload = request.get_json(silent=True) or {}
    transfer_raw = payload.get("transfer_to_user_id")
    transfer_uid = int(transfer_raw) if transfer_raw not in (None, "", "null") else None
    reason = (payload.get("reason") or "Desligamento").strip()
    try:
        report = execute_offboarding(uid, me, transfer_to_uid=transfer_uid, reason=reason)
        audit(
            "user.lgpd_offboarding",
            f"target_user_id={uid}; report_id={report.get('id')}; transfer_to={transfer_uid}; reason={reason}",
        )
        return jsonify({"status": "success", "report": report})
    except ValueError as err:
        return jsonify({"status": "error", "message": str(err)}), 400
    except Exception as ex:
        logger.error("Erro ao executar offboarding LGPD: %s", ex, exc_info=True)
        return jsonify({"status": "error", "message": "Erro interno ao executar desligamento LGPD."}), 500


@lgpd_offboarding_bp.route("/api/users/offboarding/history", methods=["GET"])
@login_required
def api_offboarding_history():
    """Lista relatórios situacionais de desligamento LGPD gravados."""
    me = current_user()
    if not user_has_permission(me, "users_lgpd_offboarding"):
        return _deny()
    try:
        reports = list_offboarding_reports(limit=50)
        return jsonify({"status": "success", "reports": reports})
    except Exception as ex:
        logger.error("Erro ao listar histórico LGPD: %s", ex, exc_info=True)
        return jsonify({"status": "error", "message": "Erro ao carregar histórico LGPD."}), 500


@lgpd_offboarding_bp.route("/api/users/offboarding/<int:report_id>", methods=["GET"])
@login_required
def api_offboarding_report_detail(report_id: int):
    """Retorna um Relatório Situacional LGPD específico."""
    me = current_user()
    if not user_has_permission(me, "users_lgpd_offboarding"):
        return _deny()
    rep = get_offboarding_report(report_id)
    if not rep:
        return jsonify({"status": "error", "message": "Relatório não encontrado."}), 404
    return jsonify({"status": "success", "report": rep})

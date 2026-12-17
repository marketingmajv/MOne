"""
M-One Employee Quality Report Routes (routes/employee_quality_report_routes.py)
Rotas modulares do Relatório Individual de Qualidade da Informação & Psicologia Social.
Protegidas pela feature flag Beta Restrito `employee_quality_report`.
Segregação modular estrita (< 500 linhas).
"""

from __future__ import annotations

import logging
from flask import Blueprint, jsonify, request

from routes.helpers import current_user, login_required, user_has_permission
from services.employee_quality_report_service import (
    get_quality_report,
    save_quality_report,
    suggest_quality_report_with_ai,
)
from services.employee_reports_data import is_admin_viewer
from services.employee_reports_service import get_all_cycles

logger = logging.getLogger(__name__)

employee_quality_report_bp = Blueprint("employee_quality_report", __name__)


def _is_admin(me: dict) -> bool:
    return is_admin_viewer(
        (me.get("username") or "").lower().strip(),
        (me.get("role") or "").lower().strip(),
    )


def _has_quality_beta(me: dict) -> bool:
    return bool(user_has_permission(me, "employee_quality_report"))


@employee_quality_report_bp.route("/api/relatorio/qualidade/<int:cycle_id>/<employee_key>", methods=["GET"])
@login_required
def api_get_quality_report(cycle_id: int, employee_key: str):
    """Retorna o Relatório Individual de Qualidade e Status de Avaliação pela Gerência."""
    me = current_user() or {}
    if not _has_quality_beta(me):
        return jsonify({"success": False, "error": "Recurso em Beta Restrito."}), 403

    username = (me.get("username") or "").lower().strip()
    is_admin = _is_admin(me)
    if not is_admin and username != employee_key.lower().strip():
        return jsonify({"success": False, "error": "Acesso não autorizado."}), 403

    try:
        cycles = get_all_cycles()
        cycle_obj = next((c for c in cycles if c.get("id") == cycle_id), None)
        cycle_title = cycle_obj.get("title", "Ciclo Atual") if cycle_obj else "Ciclo Atual"
        data = get_quality_report(cycle_id, employee_key, cycle_title=cycle_title)

        # Se for o colaborador comum e ainda não foi liberado, oculta notas/mensagem e mantém apenas status vivo + streak
        if not is_admin and not data["quality"].get("is_released"):
            data["quality"] = {
                "is_released": False,
                "clarity_score": None,
                "depth_score": None,
                "utility_score": None,
                "overall_quality_pct": None,
                "impact_badge": "",
                "impact_message": "",
                "released_at": "",
                "released_by": "",
            }
            data["whatsapp_message"] = ""

        return jsonify({"success": True, "data": data})
    except Exception as exc:
        logger.error("Erro ao obter relatório de qualidade (%s, ciclo %s): %s", employee_key, cycle_id, exc, exc_info=True)
        return jsonify({"success": False, "error": str(exc)}), 500


@employee_quality_report_bp.route("/api/relatorio/qualidade/salvar", methods=["POST"])
@login_required
def api_save_quality_report():
    """Salva e opcionalmente libera o Relatório de Qualidade da Informação (Diretoria)."""
    me = current_user() or {}
    if not _is_admin(me) or not _has_quality_beta(me):
        return jsonify({"success": False, "error": "Acesso restrito à Diretoria habilitada no Beta."}), 403

    payload = request.get_json(silent=True) or {}
    cycle_id = payload.get("cycle_id")
    employee_key = payload.get("employee_key")
    if not cycle_id or not employee_key:
        return jsonify({"success": False, "error": "cycle_id e employee_key são obrigatórios."}), 400

    try:
        reviewer = me.get("name") or me.get("username") or "Diretoria"
        updated = save_quality_report(int(cycle_id), str(employee_key), payload, reviewer)
        return jsonify({
            "success": True,
            "message": "Relatório de Qualidade liberado para o colaborador!" if payload.get("is_released") else "Rascunho de Qualidade salvo!",
            "data": updated,
        })
    except Exception as exc:
        logger.error("Erro ao salvar relatório de qualidade: %s", exc, exc_info=True)
        return jsonify({"success": False, "error": str(exc)}), 500


@employee_quality_report_bp.route("/api/relatorio/qualidade/sugerir-ia", methods=["POST"])
@login_required
def api_suggest_quality_report_ai():
    """Sugere via IA os pilares de qualidade e impacto para revisão manual da Diretoria."""
    me = current_user() or {}
    if not _is_admin(me) or not _has_quality_beta(me):
        return jsonify({"success": False, "error": "Acesso restrito à Diretoria habilitada no Beta."}), 403

    payload = request.get_json(silent=True) or {}
    cycle_id = payload.get("cycle_id")
    employee_key = payload.get("employee_key")
    if not cycle_id or not employee_key:
        return jsonify({"success": False, "error": "cycle_id e employee_key são obrigatórios."}), 400

    try:
        suggestion = suggest_quality_report_with_ai(int(cycle_id), str(employee_key))
        return jsonify({"success": True, "suggestion": suggestion})
    except Exception as exc:
        logger.error("Erro ao sugerir relatório de qualidade via IA: %s", exc, exc_info=True)
        return jsonify({"success": False, "error": str(exc)}), 500

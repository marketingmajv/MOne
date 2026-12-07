"""
M-One Workshop Schedule Blueprint (routes/workshop_schedule_routes.py)
Rotas da Agenda de Montagens, Revisões, Entregas e Cotas por Funcionário (Beta Restrito).
Segregação estrita modular (< 500 linhas).
"""

from __future__ import annotations

import logging
from flask import Blueprint, flash, jsonify, redirect, render_template, request, url_for
from routes.helpers import audit, current_user, login_required, user_has_permission
from services.workshop_schedule_service import (
    create_employee,
    create_schedule,
    delete_schedule,
    get_catalog_hints,
    is_workshop_manager,
    list_employees,
    list_schedules_dashboard,
    update_employee,
    update_schedule,
)

logger = logging.getLogger(__name__)

workshop_schedule_bp = Blueprint("workshop_schedule", __name__)


def _deny_api():
    return jsonify({"status": "error", "message": "Acesso restrito ao Beta de Agenda de Montagens."}), 403


@workshop_schedule_bp.route("/agenda-montagens", methods=["GET"])
@login_required
def agenda_montagens_page():
    """Renderiza a página principal da Agenda de Montagens e Entregas."""
    me = current_user()
    if not user_has_permission(me, "workshop_schedule"):
        flash("Você não tem permissão para acessar a Agenda de Montagens.", "error")
        return redirect(url_for("dashboard"))

    is_super_admin = ((me.get("username") or "").strip().lower() in {"jam", "fauzer"}) if me else False
    return render_template(
        "workshop_schedule.html",
        me=me,
        is_manager=is_workshop_manager(me),
        is_super_admin=is_super_admin,
    )


@workshop_schedule_bp.route("/api/agenda-montagens", methods=["GET"])
@login_required
def api_list_schedules():
    """Retorna dados completos da semana (agendamentos, cotas por funcionário e KPIs)."""
    me = current_user()
    if not user_has_permission(me, "workshop_schedule"):
        return _deny_api()

    week_start = (request.args.get("week") or "").strip() or None
    filters = {
        "status": (request.args.get("status") or "").strip(),
        "service_type": (request.args.get("service_type") or "").strip(),
        "employee_id": (request.args.get("employee_id") or "").strip(),
        "search": (request.args.get("search") or "").strip(),
    }
    data = list_schedules_dashboard(me, week_start_str=week_start, filters=filters)
    return jsonify({"status": "success", **data})


@workshop_schedule_bp.route("/api/agenda-montagens", methods=["POST"])
@login_required
def api_create_schedule():
    """Cria um novo agendamento de montagem, revisão ou manutenção."""
    me = current_user()
    if not user_has_permission(me, "workshop_schedule"):
        return _deny_api()

    payload = request.get_json(silent=True) or {}
    try:
        item = create_schedule(payload, me)
        audit(
            "workshop_schedule_create",
            f"Agendamento #{item['id']} ({item['service_type']}) — {item['customer_name']} / {item['vehicle_model']}",
        )
        return jsonify({"status": "success", "item": item}), 201
    except ValueError as err:
        return jsonify({"status": "error", "message": str(err)}), 400
    except Exception as ex:
        logger.error("Erro ao criar agendamento: %s", ex, exc_info=True)
        return jsonify({"status": "error", "message": "Erro interno ao salvar agendamento."}), 500


@workshop_schedule_bp.route("/api/agenda-montagens/<int:item_id>", methods=["PATCH"])
@login_required
def api_update_schedule(item_id: int):
    """Atualiza agendamento existente (dono ou gerência)."""
    me = current_user()
    if not user_has_permission(me, "workshop_schedule"):
        return _deny_api()

    payload = request.get_json(silent=True) or {}
    try:
        item = update_schedule(item_id, payload, me)
        audit("workshop_schedule_update", f"Agendamento #{item_id} atualizado (status={item['status']})")
        return jsonify({"status": "success", "item": item})
    except PermissionError as err:
        return jsonify({"status": "error", "message": str(err)}), 403
    except ValueError as err:
        return jsonify({"status": "error", "message": str(err)}), 404
    except Exception as ex:
        logger.error("Erro ao atualizar agendamento %s: %s", item_id, ex, exc_info=True)
        return jsonify({"status": "error", "message": "Erro interno ao atualizar agendamento."}), 500


@workshop_schedule_bp.route("/api/agenda-montagens/<int:item_id>", methods=["DELETE"])
@login_required
def api_delete_schedule(item_id: int):
    """Exclui agendamento (dono ou gerência)."""
    me = current_user()
    if not user_has_permission(me, "workshop_schedule"):
        return _deny_api()

    try:
        delete_schedule(item_id, me)
        audit("workshop_schedule_delete", f"Agendamento #{item_id} excluído")
        return jsonify({"status": "success"})
    except PermissionError as err:
        return jsonify({"status": "error", "message": str(err)}), 403
    except ValueError as err:
        return jsonify({"status": "error", "message": str(err)}), 404
    except Exception as ex:
        logger.error("Erro ao excluir agendamento %s: %s", item_id, ex, exc_info=True)
        return jsonify({"status": "error", "message": "Erro interno ao excluir agendamento."}), 500


@workshop_schedule_bp.route("/api/agenda-montagens/hints", methods=["GET"])
@login_required
def api_catalog_hints():
    """Retorna sugestões de modelos e pedidos recentes para autocomplete."""
    me = current_user()
    if not user_has_permission(me, "workshop_schedule"):
        return _deny_api()
    return jsonify({"status": "success", **get_catalog_hints()})


@workshop_schedule_bp.route("/api/agenda-montagens/employees", methods=["GET"])
@login_required
def api_list_employees():
    """Lista funcionários da oficina e suas cotas semanais."""
    me = current_user()
    if not user_has_permission(me, "workshop_schedule"):
        return _deny_api()
    return jsonify({"status": "success", "employees": list_employees(include_inactive=True)})


@workshop_schedule_bp.route("/api/agenda-montagens/employees", methods=["POST"])
@login_required
def api_create_employee():
    """Cadastra novo funcionário da oficina com cota semanal (apenas gerência)."""
    me = current_user()
    if not user_has_permission(me, "workshop_schedule") or not is_workshop_manager(me):
        return jsonify({"status": "error", "message": "Apenas a gerência pode cadastrar funcionários e cotas."}), 403

    payload = request.get_json(silent=True) or {}
    try:
        emp = create_employee(payload)
        audit("workshop_employee_create", f"Funcionário {emp['name']} cadastrado (M={emp['weekly_assembly_quota']}, R={emp['weekly_revision_quota']})")
        return jsonify({"status": "success", "employee": emp}), 201
    except ValueError as err:
        return jsonify({"status": "error", "message": str(err)}), 400


@workshop_schedule_bp.route("/api/agenda-montagens/employees/<int:emp_id>", methods=["PATCH"])
@login_required
def api_update_employee(emp_id: int):
    """Atualiza funcionário e cotas semanais (apenas gerência)."""
    me = current_user()
    if not user_has_permission(me, "workshop_schedule") or not is_workshop_manager(me):
        return jsonify({"status": "error", "message": "Apenas a gerência pode alterar cotas de funcionários."}), 403

    payload = request.get_json(silent=True) or {}
    try:
        emp = update_employee(emp_id, payload)
        audit("workshop_employee_update", f"Funcionário #{emp_id} ({emp['name']}) atualizado (M={emp['weekly_assembly_quota']}, R={emp['weekly_revision_quota']}, ativo={emp['is_active']})")
        return jsonify({"status": "success", "employee": emp})
    except ValueError as err:
        return jsonify({"status": "error", "message": str(err)}), 400

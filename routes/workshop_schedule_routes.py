"""
M-One Workshop Schedule Blueprint (routes/workshop_schedule_routes.py)
Rotas da Agenda de Montagens, Cotas Diárias/Semanais, Níveis de Acesso e Modo TV da Oficina.
Segregação estrita modular (< 500 linhas).
"""

from __future__ import annotations

import hmac
import logging
from flask import Blueprint, flash, jsonify, redirect, render_template, request, url_for
from routes.helpers import audit, current_user, login_required, user_has_permission
from services.workshop_schedule_service import (
    create_employee,
    create_schedule,
    delete_schedule,
    get_catalog_hints,
    get_tv_token,
    get_user_workshop_level,
    is_workshop_manager,
    list_access_rules,
    list_employees,
    list_schedules_dashboard,
    moderate_schedule_overflow,
    rotate_tv_token,
    set_user_access_level,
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
    workshop_level = get_user_workshop_level(me)
    can_quota_moderation = bool(me and workshop_level == "manager")
    can_photo_check = bool(
        me and (user_has_permission(me, "workshop_photo_check") or user_has_permission(me, "workshop_photo_view"))
    )
    return render_template(
        "workshop_schedule.html",
        me=me,
        is_manager=(workshop_level == "manager"),
        workshop_level=workshop_level,
        is_super_admin=is_super_admin,
        can_quota_moderation=can_quota_moderation,
        can_photo_check=can_photo_check,
        tv_token=get_tv_token() if workshop_level == "manager" else "",
    )


@workshop_schedule_bp.route("/oficina/tv", methods=["GET"])
def oficina_tv_page():
    """Painel Modo TV somente leitura para os mecânicos na oficina."""
    token = (request.args.get("token") or "").strip()
    valid_token = get_tv_token()
    me = current_user()
    has_login_access = bool(me and user_has_permission(me, "workshop_schedule"))

    is_valid_tv = bool(token and valid_token and hmac.compare_digest(token, valid_token))
    if not has_login_access and not is_valid_tv:
        return render_template("workshop_tv.html", unauthorized=True, dashboard=None), 403

    week_start = (request.args.get("week") or "").strip() or None
    dashboard = list_schedules_dashboard(None, week_start_str=week_start, filters={})
    return render_template("workshop_tv.html", unauthorized=False, dashboard=dashboard, token=token)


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
    lvl = get_user_workshop_level(me)
    if lvl != "manager":
        data["overflow_alerts"] = []
    return jsonify({"status": "success", "workshop_level": lvl, **data})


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
            f"Agendamento #{item['id']} ({item['service_type']}) — {item['customer_name']} / {item['vehicle_model']} / Chassi {item['chassis'] or 'SEM CHASSI'}",
        )
        return jsonify({"status": "success", "item": item}), 201
    except PermissionError as err:
        return jsonify({"status": "error", "message": str(err)}), 403
    except ValueError as err:
        return jsonify({"status": "error", "message": str(err)}), 400
    except Exception as ex:
        logger.error("Erro ao criar agendamento: %s", ex, exc_info=True)
        return jsonify({"status": "error", "message": "Erro interno ao salvar agendamento."}), 500


@workshop_schedule_bp.route("/api/agenda-montagens/<int:item_id>/moderate-overflow", methods=["POST"])
@login_required
def api_moderate_overflow(item_id: int):
    """Modera estouro de cota (reagendar próxima semana ou marcar como cota excedente)."""
    me = current_user()
    if not user_has_permission(me, "workshop_schedule") or not is_workshop_manager(me):
        return _deny_api()
    payload = request.get_json(silent=True) or {}
    action = (payload.get("action") or "").strip()
    try:
        item = moderate_schedule_overflow(item_id, action, me)
        audit("workshop_overflow_moderate", f"Agendamento #{item_id} moderado: {action}")
        return jsonify({"status": "success", "item": item})
    except PermissionError as err:
        return jsonify({"status": "error", "message": str(err)}), 403
    except ValueError as err:
        return jsonify({"status": "error", "message": str(err)}), 400
    except Exception as ex:
        logger.error("Erro ao moderar estouro: %s", ex, exc_info=True)
        return jsonify({"status": "error", "message": "Erro interno ao moderar estouro."}), 500


@workshop_schedule_bp.route("/api/agenda-montagens/overflow-summary", methods=["GET"])
@login_required
def api_overflow_summary():
    """Resumo leve de estouros de cota para o badge vermelho na sidebar da gerência."""
    me = current_user()
    if not (me and user_has_permission(me, "workshop_schedule") and is_workshop_manager(me)):
        return jsonify({"success": True, "count": 0, "summary": ""})
    try:
        data = list_schedules_dashboard(me, filters={})
        alerts = data.get("overflow_alerts") or []
        summary = f"{len(alerts)} agendamento(s) aguardando moderação ({alerts[0]['reason']})" if alerts else ""
        return jsonify({"success": True, "count": len(alerts), "summary": summary})
    except Exception:
        return jsonify({"success": True, "count": 0, "summary": ""})


@workshop_schedule_bp.route("/api/agenda-montagens/<int:item_id>", methods=["PATCH"])
@login_required
def api_update_schedule(item_id: int):
    """Atualiza agendamento existente (gerência ou dono)."""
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
        return jsonify({"status": "error", "message": str(err)}), 400
    except Exception as ex:
        logger.error("Erro ao atualizar agendamento %s: %s", item_id, ex, exc_info=True)
        return jsonify({"status": "error", "message": "Erro interno ao atualizar agendamento."}), 500


@workshop_schedule_bp.route("/api/agenda-montagens/<int:item_id>", methods=["DELETE"])
@login_required
def api_delete_schedule(item_id: int):
    """Exclui agendamento (gerência ou dono)."""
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
    """Retorna sugestões de modelos, pedidos recentes e chassis do estoque."""
    me = current_user()
    if not user_has_permission(me, "workshop_schedule"):
        return _deny_api()
    return jsonify({"status": "success", **get_catalog_hints()})


@workshop_schedule_bp.route("/api/agenda-montagens/employees", methods=["GET"])
@login_required
def api_list_employees():
    """Lista funcionários da oficina e suas cotas diárias/semanais."""
    me = current_user()
    if not user_has_permission(me, "workshop_schedule"):
        return _deny_api()
    return jsonify({"status": "success", "employees": list_employees(include_inactive=True)})


@workshop_schedule_bp.route("/api/agenda-montagens/employees", methods=["POST"])
@login_required
def api_create_employee():
    """Cadastra novo funcionário da oficina com cota (apenas gerência)."""
    me = current_user()
    if not user_has_permission(me, "workshop_schedule") or not is_workshop_manager(me):
        return jsonify({"status": "error", "message": "Apenas a gerência da oficina pode cadastrar funcionários e cotas."}), 403

    payload = request.get_json(silent=True) or {}
    try:
        emp = create_employee(payload)
        audit("workshop_employee_create", f"Funcionário {emp['name']} cadastrado ({emp['quota_period']})")
        return jsonify({"status": "success", "employee": emp}), 201
    except ValueError as err:
        return jsonify({"status": "error", "message": str(err)}), 400


@workshop_schedule_bp.route("/api/agenda-montagens/employees/<int:emp_id>", methods=["PATCH"])
@login_required
def api_update_employee(emp_id: int):
    """Atualiza funcionário e cotas diárias/semanais (apenas gerência)."""
    me = current_user()
    if not user_has_permission(me, "workshop_schedule") or not is_workshop_manager(me):
        return jsonify({"status": "error", "message": "Apenas a gerência da oficina pode alterar cotas."}), 403

    payload = request.get_json(silent=True) or {}
    try:
        emp = update_employee(emp_id, payload)
        audit("workshop_employee_update", f"Funcionário #{emp_id} ({emp['name']}) atualizado")
        return jsonify({"status": "success", "employee": emp})
    except ValueError as err:
        return jsonify({"status": "error", "message": str(err)}), 400


@workshop_schedule_bp.route("/api/agenda-montagens/access-rules", methods=["GET"])
@login_required
def api_list_access_rules():
    """Lista níveis de acesso específicos dos usuários no módulo da oficina."""
    me = current_user()
    if not user_has_permission(me, "workshop_schedule") or not is_workshop_manager(me):
        return jsonify({"status": "error", "message": "Acesso restrito à gerência da oficina."}), 403
    return jsonify({"status": "success", "rules": list_access_rules()})


@workshop_schedule_bp.route("/api/agenda-montagens/access-rules", methods=["POST"])
@login_required
def api_set_access_rule():
    """Define o nível de acesso específico (manager/seller/viewer) de um usuário."""
    me = current_user()
    if not user_has_permission(me, "workshop_schedule") or not is_workshop_manager(me):
        return jsonify({"status": "error", "message": "Acesso restrito à gerência da oficina."}), 403

    payload = request.get_json(silent=True) or {}
    try:
        rule = set_user_access_level(payload.get("username", ""), payload.get("access_level", ""), me)
        audit("workshop_access_update", f"Nível na oficina de @{rule['username']} alterado para {rule['access_level']}")
        return jsonify({"status": "success", "rule": rule})
    except ValueError as err:
        return jsonify({"status": "error", "message": str(err)}), 400


@workshop_schedule_bp.route("/api/agenda-montagens/tv-token/rotate", methods=["POST"])
@login_required
def api_rotate_tv_token():
    """Regenera o token do Painel Modo TV da oficina."""
    me = current_user()
    if not user_has_permission(me, "workshop_schedule") or not is_workshop_manager(me):
        return jsonify({"status": "error", "message": "Acesso restrito à gerência da oficina."}), 403
    new_token = rotate_tv_token()
    audit("workshop_tv_token_rotate", "Token do Painel Modo TV da oficina regenerado")
    return jsonify({"status": "success", "tv_token": new_token})

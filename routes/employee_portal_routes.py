"""
M-One Employee Portal Routes (routes/employee_portal_routes.py)
Página dedicada para preenchimento individual de relatórios semanais,
visualização de prazos com cronômetro, histórico de submissões e gamificação.
Segregação modular estrita (< 500 linhas).
"""

from __future__ import annotations

import logging
from datetime import datetime
from flask import Blueprint, jsonify, render_template, request, session, url_for, redirect

from routes.helpers import current_user, login_required, user_has_permission
from services.employee_quality_report_service import get_quality_report
from services.date_utils import format_brasilia_dt, get_brasilia_now, to_brasilia_naive
from services.employee_docx_importer_service import process_docx_upload
from services.employee_gamification_service import (
    award_report_points,
    ensure_gamification_schema,
    get_employee_gamification_profile,
)
from services.employee_reports_data import REPORTING_EMPLOYEES, get_reporting_employee_meta
from services.employee_reports_service import (
    get_all_cycles,
    get_employee_report,
    get_or_create_current_cycle,
    save_or_submit_report,
)

logger = logging.getLogger(__name__)

employee_portal_bp = Blueprint("employee_portal", __name__)


def resolve_employee_key_for_user(user: dict) -> str:
    """Resolve a chave de colaborador associada ao usuário autenticado."""
    username = (user.get("username") or "").lower().strip()
    if username in REPORTING_EMPLOYEES:
        return username
    # Busca por nome caso o username seja diferente
    for key, meta in REPORTING_EMPLOYEES.items():
        if meta.get("username", "").lower() == username:
            return key
    return username


@employee_portal_bp.route("/meu-relatorio")
@login_required
def meu_relatorio():
    """Página dedicada do colaborador para preenchimento e acompanhamento do relatório semanal."""
    ensure_gamification_schema()
    me = current_user()
    if not me:
        return redirect(url_for("login"))

    emp_key = resolve_employee_key_for_user(me)
    meta = get_reporting_employee_meta(emp_key)

    # Se for admin sem perguntas diretas na cartilha, usa visão de simulação ou cargo padrão
    if not meta:
        emp_key = "fauzer"
        meta = get_reporting_employee_meta(emp_key)

    all_cycles = get_all_cycles()
    latest_cycle = get_or_create_current_cycle()
    selected_cycle_id = request.args.get("cycle_id", type=int)
    current_cycle = None
    if selected_cycle_id:
        current_cycle = next((c for c in all_cycles if c["id"] == selected_cycle_id), None)
    if not current_cycle:
        current_cycle = latest_cycle

    is_previous_cycle = bool(current_cycle["id"] != latest_cycle["id"])

    report = get_employee_report(current_cycle["id"], emp_key)
    meta = get_reporting_employee_meta(
        emp_key,
        existing_answers=report.get("answers") if isinstance(report, dict) else None,
        is_historical_cycle=is_previous_cycle,
    ) or meta
    profile = get_employee_gamification_profile(emp_key)

    # Permissões de edição e governança
    is_fauzer = (emp_key == "fauzer") or ((me.get("username") or "").strip().lower() == "fauzer")
    is_edit_unlocked = bool(report.get("is_edit_unlocked")) or bool(current_cycle.get("edit_unlocked_all"))
    edit_request_status = report.get("edit_request_status")
    edit_request_reason = report.get("edit_request_reason") or ""

    deadline_val = current_cycle.get("deadline")
    deadline_dt = to_brasilia_naive(deadline_val) or get_brasilia_now()
    now = get_brasilia_now()
    is_editable = True
    if is_fauzer:
        is_editable = True
    elif is_edit_unlocked:
        # Gerência liberou expressamente a edição para o colaborador
        is_editable = True
    elif is_previous_cycle:
        # Ciclo anterior: congelado para edição
        is_editable = False
    else:
        # Ciclo corrente: editável se dentro do prazo e ainda não revisado
        if now > deadline_dt and report.get("status") in ("submitted_on_time", "submitted_late"):
            is_editable = False
        if report.get("reviewed_at"):
            is_editable = False

    is_feedback_released = bool(report.get("is_feedback_released")) or bool(current_cycle.get("feedback_released_all"))
    feedback_eval = {}
    feedback_desired = {}
    director_comments = {}
    agreements_jam_geysa = report.get("agreements_jam_geysa") or ""
    agreements_fauzer = report.get("agreements_fauzer") or ""
    if is_feedback_released:
        import json
        try:
            feedback_eval = json.loads(report.get("evaluation_json") or "{}")
        except Exception:
            feedback_eval = {}
        try:
            feedback_desired = json.loads(report.get("desired_answers_json") or "{}")
        except Exception:
            feedback_desired = {}
        try:
            director_comments = json.loads(report.get("director_comments_json") or "{}")
        except Exception:
            director_comments = {}

    can_quality_report = bool(user_has_permission(me, "employee_quality_report"))
    quality_report = {}
    if can_quality_report:
        try:
            quality_report = get_quality_report(
                current_cycle["id"], emp_key, cycle_title=current_cycle.get("title", "Ciclo Atual")
            )
            is_admin_user = (me.get("role") or "").lower().strip() in ("admin", "support")
            if not is_admin_user and not (quality_report.get("quality") or {}).get("is_released"):
                quality_report["quality"] = {"is_released": False}
                quality_report["whatsapp_message"] = ""
        except Exception as exc:
            logger.warning("Erro ao carregar quality_report no portal: %s", exc)

    return render_template(
        "employee_portal.html",
        me=me,
        meta=meta,
        cycle=current_cycle,
        latest_cycle=latest_cycle,
        all_cycles=all_cycles,
        is_previous_cycle=is_previous_cycle,
        is_edit_unlocked=is_edit_unlocked,
        edit_request_status=edit_request_status,
        edit_request_reason=edit_request_reason,
        report=report,
        profile=profile,
        is_editable=is_editable,
        is_fauzer=is_fauzer,
        is_feedback_released=is_feedback_released,
        feedback_eval=feedback_eval,
        feedback_desired=feedback_desired,
        director_comments=director_comments,
        agreements_jam_geysa=agreements_jam_geysa,
        agreements_fauzer=agreements_fauzer,
        can_quality_report=can_quality_report,
        quality_report=quality_report,
        now_iso=now.isoformat(),
        deadline_iso=deadline_dt.isoformat() if hasattr(deadline_dt, "isoformat") else str(deadline_dt),
    )


@employee_portal_bp.route("/api/meu-relatorio/status", methods=["GET"])
@login_required
def api_meu_relatorio_status():
    """Retorna o estado atualizado do ciclo, relatório e pontuação do colaborador logado."""
    me = current_user()
    emp_key = resolve_employee_key_for_user(me)
    meta = get_reporting_employee_meta(emp_key) or get_reporting_employee_meta("fauzer")

    current_cycle = get_or_create_current_cycle()
    report = get_employee_report(current_cycle["id"], emp_key)
    profile = get_employee_gamification_profile(emp_key)

    is_fauzer = (emp_key == "fauzer") or ((me.get("username") or "").strip().lower() == "fauzer")
    is_editable = True
    if not is_fauzer:
        deadline_val = current_cycle.get("deadline")
        deadline_dt = to_brasilia_naive(deadline_val) or get_brasilia_now()
        if get_brasilia_now() > deadline_dt and report.get("status") in ("submitted_on_time", "submitted_late"):
            is_editable = False
        if report.get("reviewed_at"):
            is_editable = False

    return jsonify({
        "status": "success",
        "employee_key": emp_key,
        "is_fauzer": is_fauzer,
        "is_editable": is_editable,
        "cycle": current_cycle,
        "meta": meta,
        "report": report,
        "profile": profile,
    })


@employee_portal_bp.route("/api/meu-relatorio/salvar", methods=["POST"])
@login_required
def api_meu_relatorio_salvar():
    """Salva rascunho ou submete oficialmente o relatório do colaborador."""
    me = current_user()
    emp_key = resolve_employee_key_for_user(me)
    meta = get_reporting_employee_meta(emp_key) or get_reporting_employee_meta("fauzer")

    data = request.get_json(silent=True) or {}
    try:
        cycle_id = int(data.get("cycle_id") or 0)
    except (ValueError, TypeError):
        cycle_id = 0
    if cycle_id <= 0:
        current_cycle = get_or_create_current_cycle()
        cycle_id = current_cycle["id"]

    answers = data.get("answers") or {}
    is_draft = bool(data.get("is_draft", False))

    try:
        saved = save_or_submit_report(
            cycle_id=cycle_id,
            user_id=me.get("id"),
            employee_key=emp_key,
            answers=answers,
            is_draft=is_draft,
        )

        points = 0
        if not is_draft:
            report_status = saved.get("status") or "submitted_on_time"
            points = award_report_points(cycle_id, emp_key, report_status)

        profile = get_employee_gamification_profile(emp_key)

        msg = "💾 Rascunho salvo com sucesso na nuvem." if is_draft else f"🎉 Relatório oficial entregue com sucesso! Você ganhou +{points} pontos!"
        return jsonify({
            "status": "success",
            "message": msg,
            "is_draft": is_draft,
            "points_awarded": points,
            "report": saved,
            "profile": profile,
        })
    except Exception as ex:
        logger.error("Erro ao salvar relatório do colaborador: %s", ex, exc_info=True)
        return jsonify({"status": "error", "message": f"Erro ao salvar: {str(ex)}"}), 500


@employee_portal_bp.route("/api/meu-relatorio/upload", methods=["POST"])
@login_required
def api_meu_relatorio_upload():
    """Recebe upload de relatório Word (.docx) ou texto (.txt) do próprio colaborador e extrai respostas."""
    me = current_user()
    emp_key = resolve_employee_key_for_user(me)

    current_cycle = get_or_create_current_cycle()
    cycle_id = request.form.get("cycle_id", type=int) or current_cycle["id"]
    force = request.form.get("force", "").lower() in ("true", "1")
    file = request.files.get("file")

    if not file:
        return jsonify({"status": "error", "message": "Nenhum arquivo enviado."}), 400

    from services.upload_security_service import validate_file_storage
    ok, err_msg = validate_file_storage(file, {"ooxml", "ole2", "text", "pdf"}, max_mb=15)
    if not ok:
        return jsonify({"status": "error", "message": err_msg}), 400

    try:
        file_bytes = file.read()
        result = process_docx_upload(
            cycle_id=cycle_id,
            employee_key=emp_key,
            file_bytes=file_bytes,
            original_filename=file.filename or f"{emp_key}.docx",
            user_id=me.get("id"),
            force=force,
        )

        if result.get("status") == "success":
            points = award_report_points(cycle_id, emp_key, "submitted_on_time")
            result["points_awarded"] = points
            result["profile"] = get_employee_gamification_profile(emp_key)

        return jsonify(result)
    except Exception as ex:
        logger.error("Erro no upload do portal do colaborador: %s", ex, exc_info=True)
        return jsonify({"status": "error", "message": f"Falha no processamento: {str(ex)}"}), 500


@employee_portal_bp.route("/api/meu-relatorio/historico", methods=["GET"])
@login_required
def api_meu_relatorio_historico():
    """Retorna o histórico pessoal de relatórios do colaborador autenticado."""
    me = current_user()
    emp_key = resolve_employee_key_for_user(me)
    profile = get_employee_gamification_profile(emp_key)
    return jsonify({
        "status": "success",
        "employee_key": emp_key,
        "profile": profile,
    })


@employee_portal_bp.route("/api/meu-relatorio/solicitar-edicao", methods=["POST"])
@login_required
def api_solicitar_edicao():
    """Recebe a solicitação de liberação de edição do colaborador para determinado ciclo."""
    from services.employee_governance_service import request_report_edit
    me = current_user()
    emp_key = resolve_employee_key_for_user(me)
    payload = request.get_json(silent=True) or {}
    try:
        cycle_id = int(payload.get("cycle_id") or 0)
    except (ValueError, TypeError):
        cycle_id = 0
    if cycle_id <= 0:
        return jsonify({"success": False, "error": "ID do ciclo inválido."}), 400

    reason = payload.get("reason", "")
    res = request_report_edit(cycle_id, emp_key, reason, user_id=me.get("id"))
    return jsonify(res)


def _check_admin_access() -> bool:
    from services.employee_reports_data import is_admin_viewer
    me = current_user() or {}
    return is_admin_viewer((me.get("username") or "").lower().strip(), (me.get("role") or "").lower().strip())


@employee_portal_bp.route("/api/gestao-interna/perguntas", methods=["GET"])
@login_required
def api_get_employee_questions():
    """Retorna os colaboradores e todas as suas perguntas (ativas e ocultas) para o modal de edição."""
    if not _check_admin_access():
        return jsonify({"success": False, "error": "Acesso restrito à Diretoria e Administradores."}), 403

    emp_key = (request.args.get("employee_key") or "").lower().strip()
    try:
        from services.employee_questions_service import get_editor_payload
        data = get_editor_payload(emp_key)
        return jsonify({"success": True, "data": data})
    except Exception as e:
        logger.error("Erro ao carregar editor de perguntas: %s", e, exc_info=True)
        return jsonify({"success": False, "error": str(e)}), 500


@employee_portal_bp.route("/api/gestao-interna/perguntas/salvar", methods=["POST"])
@login_required
def api_save_employee_questions():
    """Salva a lista de perguntas customizadas de um colaborador (adição, edição, ocultação, ordem, exclusão)."""
    if not _check_admin_access():
        return jsonify({"success": False, "error": "Acesso restrito à Diretoria e Administradores."}), 403

    payload = request.get_json(silent=True) or {}
    emp_key = (payload.get("employee_key") or "").lower().strip()
    questions = payload.get("questions") or []

    if not emp_key:
        return jsonify({"success": False, "error": "Colaborador obrigatório."}), 400

    try:
        from services.employee_questions_service import save_employee_questions
        me = current_user() or {}
        data = save_employee_questions(emp_key, questions, operator=(me.get("username") or "diretoria"))
        return jsonify({
            "success": True,
            "message": f"Perguntas de @{emp_key} salvas e atualizadas com sucesso!",
            "data": data,
        })
    except Exception as e:
        logger.error("Erro ao salvar perguntas de %s: %s", emp_key, e, exc_info=True)
        return jsonify({"success": False, "error": str(e)}), 500


@employee_portal_bp.route("/api/gestao-interna/perguntas/copiar", methods=["POST"])
@login_required
def api_copy_employee_question():
    """Copia/espelha uma pergunta para a cartilha de outro colaborador."""
    if not _check_admin_access():
        return jsonify({"success": False, "error": "Acesso restrito à Diretoria e Administradores."}), 403

    payload = request.get_json(silent=True) or {}
    target_key = (payload.get("target_employee_key") or "").lower().strip()
    question_data = payload.get("question") or {}

    if not target_key or not question_data:
        return jsonify({"success": False, "error": "Colaborador de destino e dados da pergunta são obrigatórios."}), 400

    try:
        from services.employee_questions_service import copy_question_to_employee
        me = current_user() or {}
        data = copy_question_to_employee(target_key, question_data, operator=(me.get("username") or "diretoria"))
        return jsonify({
            "success": True,
            "message": f"Pergunta espelhada com sucesso para @{target_key}!",
            "data": data,
        })
    except Exception as e:
        logger.error("Erro ao copiar pergunta para %s: %s", target_key, e, exc_info=True)
        return jsonify({"success": False, "error": str(e)}), 500


@employee_portal_bp.route("/api/gestao-interna/perguntas/restaurar", methods=["POST"])
@login_required
def api_restore_employee_questions():
    """Restaura a cartilha original de perguntas de fábrica do colaborador."""
    if not _check_admin_access():
        return jsonify({"success": False, "error": "Acesso restrito à Diretoria e Administradores."}), 403

    payload = request.get_json(silent=True) or {}
    emp_key = (payload.get("employee_key") or "").lower().strip()
    if not emp_key:
        return jsonify({"success": False, "error": "Colaborador obrigatório."}), 400

    try:
        from services.employee_questions_service import restore_default_questions
        me = current_user() or {}
        data = restore_default_questions(emp_key, operator=(me.get("username") or "diretoria"))
        return jsonify({
            "success": True,
            "message": f"Cartilha original de @{emp_key} restaurada com sucesso!",
            "data": data,
        })
    except Exception as e:
        logger.error("Erro ao restaurar perguntas de %s: %s", emp_key, e, exc_info=True)
        return jsonify({"success": False, "error": str(e)}), 500


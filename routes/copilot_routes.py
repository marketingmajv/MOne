from flask import Blueprint, flash, jsonify, redirect, render_template, request, url_for
from database import db
from gemini_service import get_gemini_api_key, ask_gemini_copilot
from routes.helpers import (
    login_required,
    current_user,
    user_has_permission,
    audit
)

copilot_bp = Blueprint("copilot", __name__)


@copilot_bp.route("/copilot")
@login_required
def copilot():
    u = current_user()
    if not u or not user_has_permission(u, "copilot"):
        flash("Você não tem permissão para acessar o M-One Copilot.", "error")
        return redirect(url_for("dashboard"))
    has_key = bool(get_gemini_api_key())
    return render_template("copilot.html", has_key=has_key)


@copilot_bp.route("/api/copilot/chat", methods=["POST"])
@login_required
def copilot_chat():
    u = current_user()
    if not u:
        return jsonify({"success": False, "message": "Sessão expirada. Faça login novamente."}), 401
    if not user_has_permission(u, "copilot"):
        return jsonify({"success": False, "message": "Você não tem permissão para usar o M-One Copilot."}), 403

    data = request.get_json(silent=True) or {}
    message = (data.get("message") or "").strip()
    history = data.get("history") or []
    if not message:
        return jsonify({"success": False, "message": "Mensagem não informada."}), 400
    audit("copilot.chat", f"prompt={message[:50]}")

    with db() as conn:
        result = ask_gemini_copilot(
            user_message=message,
            history=history,
            db_conn=conn,
            user_role=u["role"],
            user_name=u["name"],
        )
    return jsonify(result)

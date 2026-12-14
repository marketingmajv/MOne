"""
M-One Authentication & Session Blueprint (routes/auth_routes.py)
Rotas de Login, Logout, Alteração de Senha, Termos de Uso e Política de Privacidade.
"""

from __future__ import annotations

from flask import Blueprint, flash, jsonify, redirect, render_template, request, session, url_for

from database import db
from routes.helpers import audit, hash_password, login_required, verify_password
from services.auth_rate_limit_service import (
    clear_login_attempts,
    consume_login_attempt,
    normalize_client_ip,
)

auth_bp = Blueprint("auth", __name__)


@auth_bp.route("/politica-de-privacidade")
@auth_bp.route("/termos-de-uso")
def privacy_policy():
    return render_template("privacy_policy.html")


@auth_bp.route("/login", methods=["GET", "POST"])
@auth_bp.route("/entrar", methods=["GET", "POST"])
def login():
    if request.method == "GET" and session.get("user_id"):
        return redirect(url_for("dashboard"))

    if request.method == "POST":
        client_ip = normalize_client_ip(request)
        username = request.form.get("username", "").strip().lower()
        password = request.form.get("password", "")
        remember = request.form.get("remember") in ["1", "on", "true", True]

        is_blocked, wait_secs = consume_login_attempt(username, client_ip)
        if is_blocked:
            mins = wait_secs // 60 + 1
            flash(f"Muitas tentativas incorretas. Por segurança, aguarde {mins} minuto(s) antes de tentar novamente.", "danger")
            return render_template("login.html"), 429
        try:
            with db() as conn:
                user = conn.execute(
                    "SELECT * FROM users WHERE LOWER(username) = LOWER(%s) AND active = TRUE",
                    (username,)
                ).fetchone()

            if user:
                is_valid, needs_rehash = verify_password(user.get("password_hash"), password)
                if is_valid:
                    clear_login_attempts(username, client_ip)
                    if needs_rehash:
                        with db() as conn:
                            conn.execute("UPDATE users SET password_hash = %s WHERE id = %s", (hash_password(password), user["id"]))
                            conn.commit()
                    session.permanent = remember
                    session["user_id"] = user["id"]
                    audit("auth.login", f"username={username}")

                    # Disparo em segundo plano do backup físico automático para administradores
                    if user.get("role") in ["admin", "support"] or username in ["jam", "fauzer"]:
                        try:
                            from services.backup_service import trigger_admin_login_backup
                            trigger_admin_login_backup(username)
                        except Exception as b_err:
                            logger.debug("Falha ao agendar backup no login: %s", b_err)

                    flash(f"Bem-vindo, {user['name']}.", "success")
                    return redirect(url_for("dashboard"))

            audit("auth.login_failed", f"username={username}; ip={client_ip}")
            flash("Usuário ou senha inválidos.", "danger")
        except Exception as e:
            flash(f"Erro de conexão com o banco de dados: {str(e)}", "danger")
    return render_template("login.html")


@auth_bp.route("/logout")
def logout():
    audit("auth.logout", "")
    session.clear()
    return redirect(url_for("login"))


@auth_bp.route("/change-password", methods=["POST"])
@login_required
def change_password():
    new_password = request.form.get("new_password", "")
    if len(new_password) < 8:
        flash("Use uma senha com pelo menos 8 caracteres.", "danger")
        return redirect(request.referrer or url_for("dashboard"))
    with db() as conn:
        conn.execute("UPDATE users SET password_hash = %s WHERE id = %s", (hash_password(new_password), session["user_id"]))
        conn.commit()
    audit("auth.password_changed", "")
    flash("Senha alterada.", "success")
    return redirect(request.referrer or url_for("dashboard"))


@auth_bp.route("/profile/phone", methods=["POST"])
@login_required
def update_profile_phone():
    """Atualiza o WhatsApp comercial do usuário autenticado no seu perfil."""
    raw_phone = request.form.get("phone", "") or (request.get_json(silent=True) or {}).get("phone", "")
    phone = "".join(ch for ch in str(raw_phone) if ch.isdigit())
    if len(phone) < 10 or len(phone) > 14:
        if request.is_json:
            return jsonify({"status": "error", "message": "Telefone inválido. Informe DDD + número (ex: 27999157162)."}), 400
        flash("Telefone inválido. Informe DDD + número com pelo menos 10 dígitos.", "danger")
        return redirect(request.referrer or url_for("dashboard"))
    with db() as conn:
        conn.execute("UPDATE users SET phone = %s WHERE id = %s", (phone, session["user_id"]))
        conn.commit()
    audit("user.phone_updated", f"user_id={session['user_id']}; phone={phone}")
    if request.is_json:
        return jsonify({"status": "success", "message": "WhatsApp comercial atualizado com sucesso!", "phone": phone})
    flash("WhatsApp comercial atualizado com sucesso!", "success")
    return redirect(request.referrer or url_for("dashboard"))

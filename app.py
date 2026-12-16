import os
import secrets
from datetime import datetime, timedelta
from dotenv import load_dotenv
from flask import Flask, flash, g, jsonify, redirect, request, session, url_for, send_from_directory

load_dotenv()
load_dotenv(".env.local")

from database import init_db
from routes import register_blueprints
from services.version_service import get_version_info
from services.telemetry_service import telemetry
from routes.helpers import (
    UPLOAD_DIR,
    current_user,
    user_has_permission,
    ROLE_LABELS,
    money,
    money_usd,
    aliquota,
    format_phone,
)
from pathlib import Path
from jinja2 import ChoiceLoader, FileSystemLoader

BASE_DIR = Path(__file__).resolve().parent
api_static_dir = BASE_DIR / "api" / "static"
static_dir = (api_static_dir if api_static_dir.exists() else (BASE_DIR / "static")) if os.environ.get("VERCEL") else (BASE_DIR / "static")

app = Flask(
    __name__,
    template_folder=str(BASE_DIR / "templates"),
    static_folder=None,
)
app.url_map.strict_slashes = False

tpl_search_dirs = [str(BASE_DIR / "templates")]
api_tpl_dir = BASE_DIR / "api" / "templates"
if api_tpl_dir.exists():
    tpl_search_dirs.append(str(api_tpl_dir))
app.jinja_loader = ChoiceLoader([FileSystemLoader(d) for d in tpl_search_dirs])

is_prod = bool(os.environ.get("RENDER") or os.environ.get("VERCEL") or os.environ.get("FLASK_ENV") == "production")
app.secret_key = (
    os.environ.get("FLASK_SECRET_KEY")
    or os.environ.get("SECRET_KEY")
    or (None if is_prod else secrets.token_hex(32))
)
if not app.secret_key:
    raise RuntimeError("FLASK_SECRET_KEY ou SECRET_KEY obrigatória em produção.")

app.config["UPLOAD_FOLDER"] = str(UPLOAD_DIR)
app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(days=60)
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
if is_prod:
    app.config["SESSION_COOKIE_SECURE"] = True
app.config["MAX_CONTENT_LENGTH"] = 512 * 1024 * 1024
app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 31536000


def generate_csrf_token() -> str:
    """Gera ou recupera o token CSRF único da sessão do usuário."""
    if "_csrf_token" not in session:
        session["_csrf_token"] = secrets.token_hex(32)
    return session["_csrf_token"]


@app.before_request
def track_telemetry_start():
    """Registra início da requisição no coletor de telemetria em memória (< 0.05 ms)."""
    p = request.path
    if not (p.startswith("/static/") or p.startswith("/public/") or p.startswith("/images/") or p in ["/healthz", "/favicon.ico"]):
        endpoint_name = request.endpoint or p
        g._telemetry_t0 = telemetry.start_request(endpoint_name)


@app.before_request
def validate_csrf():
    """Valida tokens CSRF em todas as requisições de alteração de estado (POST/PUT/DELETE/PATCH)."""
    if request.method in ["POST", "PUT", "DELETE", "PATCH"]:
        # 1. Exceção: Webhooks externos e APIs públicas/automação (ex: WhatsApp/Z-API, /api/models/, /api/c/, /solicitar-catalogo)
        if (
            request.path.startswith("/webhook/")
            or request.path.startswith("/api/models/")
            or request.path.startswith("/api/c/")
            or request.path.startswith("/api/solicitar-catalogo")
            or request.path in ["/solicitar-catalogo", "/quero-meu-catalogo"]
        ):
            return

        # 2. Exceção de testes automatizados unitários
        if app.config.get("TESTING") and "_csrf_token" not in session:
            return

        expected_token = session.get("_csrf_token")
        sent_token = (
            request.form.get("csrf_token")
            or request.headers.get("X-CSRF-Token")
            or request.headers.get("X-CSRFToken")
        )
        if not sent_token and request.is_json:
            try:
                sent_token = (request.get_json(silent=True) or {}).get("csrf_token")
            except Exception:
                sent_token = None

        # Validação segura em tempo constante (evita timing attacks)
        if not expected_token or not sent_token or not secrets.compare_digest(str(expected_token), str(sent_token)):
            import logging
            logging.getLogger(__name__).warning("Bloqueio CSRF ativado: rota=%s ip=%s", request.path, request.remote_addr)
            if request.is_json or request.headers.get("X-Requested-With") == "XMLHttpRequest":
                return jsonify({"success": False, "error": "Token de segurança CSRF inválido ou expirado."}), 403
            flash("Sua sessão de segurança expirou. Por favor, tente novamente.", "danger")
            return redirect(request.referrer or url_for("dashboard"))


@app.after_request
def apply_security_and_cache_headers(response):
    if request.path.startswith("/static/"):
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
    elif request.path.startswith("/public/images/") or request.path.startswith("/images/"):
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
    elif not response.headers.get("Cache-Control"):
        response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        response.headers["Pragma"] = "no-cache"
        response.headers["Expires"] = "0"
    # Cabeçalhos defensivos de segurança OWASP
    response.headers["X-Frame-Options"] = "SAMEORIGIN"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-XSS-Protection"] = "1; mode=block"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    if os.environ.get("VERCEL") or request.is_secure:
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    if hasattr(g, "_telemetry_t0") and not getattr(g, "_telemetry_ended", False):
        g._telemetry_ended = True
        telemetry.end_request(request.endpoint or request.path, response.status_code, g._telemetry_t0)
    return response


@app.teardown_request
def track_telemetry_teardown(exc=None):
    if hasattr(g, "_telemetry_t0") and not getattr(g, "_telemetry_ended", False):
        g._telemetry_ended = True
        telemetry.end_request(request.endpoint or request.path, 500 if exc else 200, g._telemetry_t0)


@app.route('/images/<path:filename>')
@app.route('/public/images/<path:filename>')
def serve_public_images(filename):
    from flask import send_file
    bases = [BASE_DIR, Path.cwd(), Path("/var/task"), Path("/var/task/m_one_app")]
    subs = ["static/images", "public/images", "static/img/catalog"]
    for base in bases:
        for sub in subs:
            target = base / sub / filename
            try:
                if target.is_file():
                    return send_file(str(target))
            except Exception:
                pass
    # Fallback automático para versão .webp se a URL solicitada for .jpg/.png
    stem, ext = os.path.splitext(filename)
    if ext.lower() in ('.jpg', '.jpeg', '.png'):
        webp_name = stem + '.webp'
        for base in bases:
            for sub in subs:
                target = base / sub / webp_name
                try:
                    if target.is_file():
                        return send_file(str(target), mimetype='image/webp')
                except Exception:
                    pass
    return redirect(f"https://raw.githubusercontent.com/marketingmajv/MOne/main/public/images/{filename}")


@app.route('/static/<path:filename>', endpoint='static')
def custom_static(filename):
    base = Path(__file__).resolve().parent
    cwd = Path.cwd()
    candidates = [
        base / "api" / "static" / filename,
        base / "static" / filename,
        cwd / "api" / "static" / filename,
        cwd / "static" / filename,
        Path("/var/task") / "api" / "static" / filename,
        Path("/var/task") / "static" / filename,
        Path("/var/task") / filename,
    ]
    for c in candidates:
        if c.is_file():
            return send_from_directory(str(c.parent), c.name)
    # Fallback automático para versão .webp se o arquivo pedido for .jpg/.png
    stem, ext = os.path.splitext(filename)
    if ext.lower() in ('.jpg', '.jpeg', '.png'):
        webp_filename = stem + '.webp'
        for c in candidates:
            webp_c = c.parent / (c.stem + '.webp')
            if webp_c.is_file():
                return send_from_directory(str(webp_c.parent), webp_c.name, mimetype='image/webp')
    # Fallback seguro para GitHub Raw caso o arquivo esteja commitado mas não empacotado no bundle serverless efêmero
    if any(filename.startswith(p) for p in ("uploads/", "images/", "img/", "css/", "js/")):
        return redirect(f"https://raw.githubusercontent.com/marketingmajv/MOne/main/static/{filename}")
    return jsonify({
        "error": "Static file not found",
        "requested": filename,
        "base": str(base),
        "cwd": str(cwd),
        "searched": [str(c) for c in candidates]
    }), 404


@app.route('/favicon.ico')
def favicon():
    return custom_static('favicon.ico')


@app.route('/healthz')
def healthz():
    """Healthcheck leve (sem consulta ao banco) para Render e monitores keep-alive."""
    return jsonify({"ok": True}), 200


@app.context_processor
def inject_globals():
    u = current_user()
    orig_admin_id = session.get("original_admin_id")
    return {
        "current_user": u,
        "me": u,
        "role_labels": ROLE_LABELS,
        "now": datetime.utcnow(),
        "user_has_permission": user_has_permission,
        "csrf_token": generate_csrf_token,
        "app_version": get_version_info(),
        "is_impersonating": bool(orig_admin_id),
        "original_admin_id": orig_admin_id,
        "is_high_load": telemetry.is_high_load(),
        "can_telemetry_live": user_has_permission(u, "infra_telemetry_live") if u else False,
        "can_pricing_alert": user_has_permission(u, "pricing_sheet_alert_modal") if u else False,
    }


@app.template_filter("money")
def filter_money(v):
    return money(v)


@app.template_filter("money_usd")
def filter_money_usd(v):
    return money_usd(v)


@app.template_filter("aliquota")
def filter_aliquota(v):
    return aliquota(v)


@app.template_filter("phone")
@app.template_filter("format_phone")
def filter_phone(v):
    return format_phone(v)


@app.errorhandler(413)
def request_entity_too_large(error):
    if request.is_json or request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return jsonify({"success": False, "message": "O lote de fotos excedeu o limite de requisição de 4.5MB da Vercel. Por favor, envie em lotes ligeiramente menores."}), 413
    flash("O tamanho total dos arquivos enviados ultrapassou o limite máximo de requisição da Vercel (4.5MB). Por favor, remova 1 ou 2 fotos antes de salvar.", "danger")
    return redirect(request.referrer or url_for("dashboard"))


@app.errorhandler(500)
def handle_500(e):
    import logging
    logging.getLogger(__name__).error("Erro Interno 500: %s", e, exc_info=True)
    return (
        """<!doctype html><html lang='pt-BR'><head><meta charset='utf-8'><title>Erro Interno • M-One</title>
        <style>body{background:#070b12;color:#f8fafc;font-family:sans-serif;display:flex;align-items:center;justify-content:center;height:100vh;margin:0;}
        .card{background:rgba(15,23,42,0.85);border:1px solid rgba(255,255,255,0.1);padding:40px;border-radius:18px;max-width:480px;text-align:center;}
        h2{color:#38bdf8;margin-top:0;}p{color:#94a3b8;line-height:1.5;}a{color:#00e599;text-decoration:none;font-weight:600;display:inline-block;margin-top:16px;}</style></head>
        <body><div class='card'><h2>Erro Interno no Servidor</h2><p>Ocorreu uma falha temporária ao processar sua requisição. O evento foi registrado de forma segura para análise técnica.</p><a href='/'>← Voltar para o Sistema</a></div></body></html>""",
        500,
    )


# Registra todos os Blueprints modulares com aliases de endpoint para compatibilidade total
register_blueprints(app)


if __name__ == "__main__":
    init_db()
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "5001")), debug=True)

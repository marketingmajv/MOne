"""
M-One Pricing Sync Routes (routes/pricing_sync_routes.py)
Endpoints de auditoria, sincronização manual, cron 24/7 e webhook onEdit (Google Apps Script)
para manter Outlet (aba Varejopromoção) e Atacado (aba Atacado) sincronizados com a planilha oficial.
"""

from __future__ import annotations

import logging
import os

from flask import Blueprint, jsonify, request

from routes.helpers import audit, current_user, login_required, roles_required

logger = logging.getLogger(__name__)

pricing_sync_bp = Blueprint("pricing_sync", __name__)


def _is_authorized_automation() -> bool:
    """Valida token de automação (CRON_SECRET / PRICING_WEBHOOK_SECRET) ou sessão admin."""
    secret = os.environ.get("PRICING_WEBHOOK_SECRET") or os.environ.get("CRON_SECRET") or ""
    if not secret:
        return True
    auth_header = request.headers.get("Authorization", "")
    header_token = request.headers.get("X-Webhook-Secret", "")
    query_token = request.args.get("token", "")
    if auth_header == f"Bearer {secret}" or header_token == secret or query_token == secret:
        return True
    u = current_user()
    return bool(u and u.get("role") in ("admin", "support", "finance"))


@pricing_sync_bp.route("/api/admin/pricing-sheet/audit", methods=["GET"])
@login_required
@roles_required("admin", "support", "finance")
def api_pricing_sheet_audit():
    """Retorna auditoria comparando preços atuais de Outlet e Atacado com a planilha oficial."""
    try:
        from services.pricing_sheet_sync_service import audit_channels_vs_pricing_sheet
        from services.pricing_lock_service import get_lock_status_summary
        from services.user_permission_service import user_has_permission_check
        report = audit_channels_vs_pricing_sheet()
        locks = get_lock_status_summary()
        can_manage_locks = user_has_permission_check(current_user(), "pricing_sheet_lock_control")
        return jsonify({"ok": True, "report": report, "locks": locks, "can_manage_locks": can_manage_locks})
    except Exception as e:
        logger.exception("Erro ao auditar planilha de preços: %s", e)
        return jsonify({"ok": False, "error": str(e)}), 500


@pricing_sync_bp.route("/api/admin/pricing-sheet/locks", methods=["GET", "POST"])
@login_required
@roles_required("admin", "support", "finance")
def api_pricing_sheet_locks():
    """Consulta ou alterna a trava de edição manual de preço (Beta Restrito: pricing_sheet_lock_control)."""
    from services.pricing_lock_service import get_lock_status_summary, set_channel_price_lock
    from services.user_permission_service import user_has_permission_check

    u = current_user()
    can_manage = user_has_permission_check(u, "pricing_sheet_lock_control")
    if request.method == "GET":
        return jsonify({"ok": True, **get_lock_status_summary(), "can_manage_locks": can_manage})

    if not can_manage:
        return jsonify({"ok": False, "error": "Recurso em Beta Restrito: permissão exclusiva @jam / @fauzer (ou testador delegado)."}), 403

    payload = request.get_json(silent=True) or {}
    channel = (payload.get("channel") or "").strip().lower()
    locked = bool(payload.get("locked", True))
    if channel not in ("outlet", "atacado"):
        return jsonify({"ok": False, "error": "Canal inválido (use 'outlet' ou 'atacado')."}), 400

    new_state = set_channel_price_lock(channel, locked)
    audit("pricing_sheet.lock_toggle", f"Trava de preço manual {channel.upper()} {'ATIVADA' if new_state else 'DESATIVADA'}")
    return jsonify({"ok": True, "channel": channel, "locked": new_state, **get_lock_status_summary()})


@pricing_sync_bp.route("/api/admin/pricing-sheet/item-lock", methods=["POST"])
@login_required
@roles_required("admin", "support", "finance")
def api_pricing_sheet_item_lock():
    """Define a trava individual de preço de um produto ('inherit' | 'locked' | 'unlocked')."""
    from services.pricing_lock_service import set_item_price_lock_mode
    from services.user_permission_service import user_has_permission_check

    u = current_user()
    if not user_has_permission_check(u, "pricing_sheet_lock_control"):
        return jsonify({"ok": False, "error": "Recurso em Beta Restrito: permissão exclusiva @jam / @fauzer (ou testador delegado)."}), 403

    payload = request.get_json(silent=True) or {}
    channel = (payload.get("channel") or "").strip().lower()
    mode = (payload.get("mode") or "inherit").strip().lower()
    try:
        item_id = int(payload.get("item_id"))
        res = set_item_price_lock_mode(channel, item_id, mode)
        audit("pricing_sheet.item_lock", f"Trava individual {channel.upper()} {res['name']} (ID={item_id}) -> {mode}")
        return jsonify({"ok": True, **res})
    except (TypeError, ValueError) as e:
        return jsonify({"ok": False, "error": str(e)}), 400
    except LookupError as e:
        return jsonify({"ok": False, "error": str(e)}), 404


@pricing_sync_bp.route("/api/admin/pricing-sheet/sync", methods=["POST"])
@login_required
@roles_required("admin", "support", "finance")
def api_pricing_sheet_sync():
    """Dispara sincronização imediata da planilha oficial para Outlet, Atacado ou ambos."""
    payload = request.get_json(silent=True) or {}
    target = (payload.get("channel") or request.form.get("channel") or "all").lower()
    results = {}
    try:
        if target in ("all", "outlet"):
            from services.pricing_sheet_sync_service import sync_outlet_prices_from_sheet
            results["outlet"] = sync_outlet_prices_from_sheet()
        if target in ("all", "atacado"):
            from services.atacado_service import sync_atacado_catalog
            results["atacado"] = sync_atacado_catalog()
        audit("pricing_sheet.manual_sync", f"Sincronização manual planilha oficial (canal={target})")
        return jsonify({"ok": True, "channel": target, "results": results})
    except Exception as e:
        logger.exception("Erro ao sincronizar planilha oficial: %s", e)
        return jsonify({"ok": False, "error": str(e)}), 500


@pricing_sync_bp.route("/api/webhook/pricing-sheet-sync", methods=["POST"])
def webhook_pricing_sheet_sync():
    """
    Webhook chamado automaticamente pelo Google Apps Script (onEdit)
    quando a gerência altera preços nas abas Varejopromoção ou Atacado.
    """
    if not _is_authorized_automation():
        return jsonify({"ok": False, "error": "Não autorizado"}), 401

    payload = request.get_json(silent=True) or {}
    sheet_name = (payload.get("sheet") or "").strip().lower()
    editor = (payload.get("editor") or "Google Sheets onEdit").strip()

    results = {}
    try:
        run_outlet = (not sheet_name) or ("varejo" in sheet_name) or ("promo" in sheet_name)
        run_atacado = (not sheet_name) or ("atacado" in sheet_name)

        if run_outlet:
            from services.pricing_sheet_sync_service import sync_outlet_prices_from_sheet
            results["outlet"] = sync_outlet_prices_from_sheet()
        if run_atacado:
            from services.atacado_service import sync_atacado_catalog
            results["atacado"] = sync_atacado_catalog()

        audit("pricing_sheet.webhook_sync", f"Sync automático via planilha ({sheet_name or 'ambas'}) por {editor}")
        return jsonify({"ok": True, "sheet": sheet_name or "all", "results": results})
    except Exception as e:
        logger.exception("Erro no webhook pricing-sheet-sync: %s", e)
        return jsonify({"ok": False, "error": str(e)}), 500


@pricing_sync_bp.route("/cron/atacado-sync", methods=["GET", "POST"])
@pricing_sync_bp.route("/api/cron/atacado-sync", methods=["GET", "POST"])
@pricing_sync_bp.route("/cron/pricing-sheet-sync", methods=["GET", "POST"])
@pricing_sync_bp.route("/api/cron/pricing-sheet-sync", methods=["GET", "POST"])
def cron_pricing_sheet_sync():
    """Endpoint 24/7 para cron periódico sincronizar Outlet (Varejopromoção) e Atacado."""
    if not _is_authorized_automation():
        return jsonify({"ok": False, "error": "Não autorizado"}), 401
    try:
        from services.pricing_sheet_sync_service import sync_outlet_prices_from_sheet
        from services.atacado_service import sync_atacado_catalog

        outlet_res = sync_outlet_prices_from_sheet()
        atacado_res = sync_atacado_catalog()
        audit(
            "pricing_sheet.cron_sync",
            f"Cron 24/7 executado: Outlet {outlet_res.get('updated_count', 0)} atualizado(s) | Atacado {atacado_res.get('total_models', 0)} modelo(s)",
        )
        return jsonify({"ok": True, "outlet": outlet_res, "atacado": atacado_res})
    except Exception as e:
        logger.exception("Erro no cron pricing-sheet-sync: %s", e)
        return jsonify({"ok": False, "error": str(e)}), 500

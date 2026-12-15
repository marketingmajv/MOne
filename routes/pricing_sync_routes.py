"""
M-One Pricing Sync Routes (routes/pricing_sync_routes.py)
Endpoints de auditoria, sincronização manual, cron 24/7 e webhook onEdit (Google Apps Script)
para manter Outlet (aba Varejopromoção) e Atacado (aba Atacado) sincronizados com a planilha oficial.
"""

from __future__ import annotations

import logging
import os
import time

from flask import Blueprint, jsonify, request

from routes.helpers import audit, current_user, login_required, roles_required

logger = logging.getLogger(__name__)

pricing_sync_bp = Blueprint("pricing_sync", __name__)

_ALERT_CACHE: dict = {"ts": 0.0, "data": None}
_ALERT_TTL_SECONDS = 600  # 10 minutos


def _invalidate_alert_cache() -> None:
    _ALERT_CACHE["ts"] = 0.0
    _ALERT_CACHE["data"] = None


def _build_alert_summary(force: bool = False, channel: str = "all") -> dict:
    """Compara Planilha de Preços x Canais (cache 10 min) e classifica se resolve no Admin ou Código."""
    now_ts = time.time()
    if not force and _ALERT_CACHE["data"] is not None and (now_ts - _ALERT_CACHE["ts"]) < _ALERT_TTL_SECONDS:
        base_payload = {**_ALERT_CACHE["data"], "cached": True}
    else:
        base_payload = None

    if base_payload is None:

        from database import db
        from services.pricing_sheet_sync_service import (
            _norm_text,
            audit_channels_vs_pricing_sheet,
            normalize_outlet_model_name,
        )

        report = audit_channels_vs_pricing_sheet()
        master_keys = set()
        disabled_master_keys = set()
        with db() as conn:
            for r in conn.execute("SELECT slug, name, status FROM master_products").fetchall():
                d = dict(r)
                keys_for_row = {
                    _norm_text(d.get("name") or ""),
                    _norm_text((d.get("slug") or "").replace("-", " ")),
                    _norm_text(normalize_outlet_model_name(d.get("name") or "")),
                }
                keys_for_row.discard("")
                if (d.get("status") or "active").strip().lower() != "active":
                    disabled_master_keys.update(keys_for_row)
                else:
                    master_keys.update(keys_for_row)

        alerts = []
        for channel_key, channel_label in (("outlet", "Varejo / Outlet"), ("atacado", "Atacado CNPJ")):
            ch_data = report.get(channel_key) or {}
            for item in ch_data.get("items") or []:
                st = item.get("status")
                if st == "ok":
                    continue
                if channel_key == "atacado" and st == "price_diff":
                    if item.get("db_price") == item.get("sheet_price") and (item.get("sheet_plus") or 0) == 0:
                        continue

                model_name = item.get("model") or item.get("canonical") or ""
                item_keys = {
                    _norm_text(model_name),
                    _norm_text(item.get("canonical") or ""),
                    _norm_text(normalize_outlet_model_name(model_name)),
                }
                item_keys.discard("")
                if item_keys & disabled_master_keys:
                    continue

                in_master = bool(item_keys & master_keys)

                if st == "price_diff":
                    alerts.append({
                        "channel": channel_key,
                        "channel_label": channel_label,
                        "model": model_name,
                        "type": "price_diff",
                        "type_label": "Preço Divergente",
                        "db_price": item.get("db_price"),
                        "sheet_price": item.get("sheet_price"),
                        "db_p12": item.get("db_p12"),
                        "sheet_p12": item.get("sheet_p12"),
                        "db_p18": item.get("db_p18"),
                        "sheet_p18": item.get("sheet_p18"),
                        "resolution": "admin_sync",
                        "resolution_badge": "✅ Resolve pelo Admin (1 clique)",
                        "action_hint": "Preço na planilha difere do banco. Clique em 'Sincronizar Preços Agora' para atualizar.",
                        "action_url": None,
                    })
                elif st == "missing_in_db":
                    alerts.append({
                        "channel": channel_key,
                        "channel_label": channel_label,
                        "model": model_name,
                        "type": "missing_in_db",
                        "type_label": "Novo na Planilha",
                        "db_price": None,
                        "sheet_price": item.get("sheet_price"),
                        "resolution": "admin_central" if in_master else "hybrid_code",
                        "resolution_badge": "⚙️ Resolve pelo Admin" if in_master else "⚙️ Admin + 💻 Código (fotos/ficha)",
                        "action_hint": (
                            "Já cadastrado na Central de Produtos. Ative o canal correspondente em /admin/central-produtos e sincronize."
                            if in_master
                            else "Modelo inédito no App. Cadastre na Central de Produtos; se precisar de fotos de estúdio/cutout, adicione via código."
                        ),
                        "action_url": "/admin/central-produtos",
                    })
                elif st == "not_in_sheet":
                    alerts.append({
                        "channel": channel_key,
                        "channel_label": channel_label,
                        "model": model_name,
                        "type": "not_in_sheet",
                        "type_label": "Ausente na Planilha",
                        "db_price": item.get("db_price"),
                        "sheet_price": None,
                        "resolution": "admin_or_sheet",
                        "resolution_badge": "⚠️ Admin ou Planilha",
                        "action_hint": "Produto no App sem linha correspondente na aba da planilha. Oculte no Admin ou adicione na planilha.",
                        "action_url": "/admin/outlet" if channel_key == "outlet" else "/admin/atacado",
                    })

        counts = {
            "price_diff": sum(1 for a in alerts if a["type"] == "price_diff"),
            "missing_in_db": sum(1 for a in alerts if a["type"] == "missing_in_db"),
            "not_in_sheet": sum(1 for a in alerts if a["type"] == "not_in_sheet"),
        }
        base_payload = {
            "ok": True,
            "has_alerts": len(alerts) > 0,
            "total_alerts": len(alerts),
            "counts": counts,
            "audited_at": report.get("audited_at"),
            "sheet_url": report.get("sheet_url"),
            "alerts": alerts,
            "cached": False,
        }
        _ALERT_CACHE["ts"] = now_ts
        _ALERT_CACHE["data"] = base_payload

    if channel in ("outlet", "atacado"):
        filtered = [a for a in (base_payload.get("alerts") or []) if a.get("channel") == channel]
        return {
            **base_payload,
            "channel": channel,
            "has_alerts": len(filtered) > 0,
            "total_alerts": len(filtered),
            "counts": {
                "price_diff": sum(1 for a in filtered if a["type"] == "price_diff"),
                "missing_in_db": sum(1 for a in filtered if a["type"] == "missing_in_db"),
                "not_in_sheet": sum(1 for a in filtered if a["type"] == "not_in_sheet"),
            },
            "alerts": filtered,
        }
    return {**base_payload, "channel": "all"}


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


@pricing_sync_bp.route("/api/admin/pricing-sheet/alert-summary", methods=["GET"])
@login_required
@roles_required("admin", "support", "finance")
def api_pricing_sheet_alert_summary():
    """Resumo em cache (10 min) das discrepâncias entre Planilha de Preços e Canais (Beta Restrito)."""
    from services.user_permission_service import user_has_permission_check

    if not user_has_permission_check(current_user(), "pricing_sheet_alert_modal"):
        return jsonify({"ok": False, "error": "Recurso em Beta Restrito: permissão exclusiva @jam / @fauzer (ou testador delegado)."}), 403
    try:
        force = request.args.get("force", "").lower() in ("1", "true", "yes")
        channel = (request.args.get("channel") or "all").strip().lower()
        if channel not in ("all", "outlet", "atacado"):
            channel = "all"
        return jsonify(_build_alert_summary(force=force, channel=channel))
    except Exception as e:
        logger.exception("Erro ao gerar resumo de alerta da planilha: %s", e)
        return jsonify({"ok": False, "error": str(e)}), 500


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
        _invalidate_alert_cache()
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

        _invalidate_alert_cache()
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
        _invalidate_alert_cache()
        audit(
            "pricing_sheet.cron_sync",
            f"Cron 24/7 executado: Outlet {outlet_res.get('updated_count', 0)} atualizado(s) | Atacado {atacado_res.get('total_models', 0)} modelo(s)",
        )
        return jsonify({"ok": True, "outlet": outlet_res, "atacado": atacado_res})
    except Exception as e:
        logger.exception("Erro no cron pricing-sheet-sync: %s", e)
        return jsonify({"ok": False, "error": str(e)}), 500

"""
M-One Pricing Lock Service (services/pricing_lock_service.py)
Controla a trava de edição manual de preços nos canais (Outlet e Atacado)
para modelos sincronizados com a planilha oficial de preços.
"""

from __future__ import annotations

import logging
import time
from typing import Dict, Set

logger = logging.getLogger(__name__)

_SYNCED_CACHE: Dict[str, object] = {"ts": 0.0, "outlet": set(), "atacado": set()}
_CACHE_TTL_SECONDS = 300.0


def is_channel_price_locked(channel: str) -> bool:
    """Retorna True (padrão) se a trava de edição manual estiver ligada para o canal."""
    ch = (channel or "").strip().lower()
    if ch == "outlet":
        from services.outlet_service import get_outlet_setting
        val = str(get_outlet_setting("outlet_price_lock", "1")).strip().lower()
        return val in ("1", "true", "on", "yes")
    if ch == "atacado":
        from services.atacado_service import get_atacado_setting
        val = str(get_atacado_setting("atacado_price_lock", "1")).strip().lower()
        return val in ("1", "true", "on", "yes")
    return False


def set_channel_price_lock(channel: str, locked: bool) -> bool:
    """Liga ou desliga a trava de edição manual de preços no canal."""
    ch = (channel or "").strip().lower()
    raw = "1" if locked else "0"
    if ch == "outlet":
        from services.outlet_service import set_outlet_setting
        set_outlet_setting("outlet_price_lock", raw)
        return bool(locked)
    if ch == "atacado":
        from services.atacado_service import set_atacado_setting
        set_atacado_setting("atacado_price_lock", raw)
        return bool(locked)
    raise ValueError(f"Canal inválido para trava de preço: {channel}")


def get_synced_model_keys(channel: str, force_refresh: bool = False) -> Set[str]:
    """Retorna conjunto normalizado de nomes de modelos presentes na planilha oficial."""
    from services.pricing_sheet_sync_service import (
        _norm_text,
        fetch_pricing_workbook,
        parse_atacado_sheet,
        parse_varejo_promocao_sheet,
    )

    now = time.time()
    if force_refresh or (now - float(_SYNCED_CACHE["ts"])) > _CACHE_TTL_SECONDS:
        try:
            wb = fetch_pricing_workbook()
            v_items = parse_varejo_promocao_sheet(wb)
            a_items = parse_atacado_sheet(wb)
            _SYNCED_CACHE["outlet"] = {_norm_text(k) for k in v_items.keys()}
            _SYNCED_CACHE["atacado"] = {_norm_text(k) for k in a_items.keys()}
            _SYNCED_CACHE["ts"] = now
        except Exception as e:
            logger.warning("Aviso ao atualizar cache de modelos sincronizados: %s", e)

    ch = (channel or "").strip().lower()
    return set(_SYNCED_CACHE.get(ch) or set())


def is_model_synced_with_sheet(channel: str, model_name: str) -> bool:
    """Verifica se o modelo está presente na aba correspondente da planilha oficial."""
    from services.pricing_sheet_sync_service import _norm_text, normalize_outlet_model_name

    if not model_name:
        return False
    keys = get_synced_model_keys(channel)
    ch = (channel or "").strip().lower()
    if ch == "outlet":
        return _norm_text(model_name) in keys or _norm_text(normalize_outlet_model_name(model_name)) in keys
    if ch == "atacado":
        from services.atacado_service import normalize_model_name
        return _norm_text(model_name) in keys or _norm_text(normalize_model_name(model_name)) in keys
    return False


def get_lock_status_summary() -> Dict[str, bool]:
    return {
        "outlet_locked": is_channel_price_locked("outlet"),
        "atacado_locked": is_channel_price_locked("atacado"),
    }


def _parse_specs_dict(raw_specs: object) -> Dict[str, object]:
    import json
    if isinstance(raw_specs, dict):
        return dict(raw_specs)
    if isinstance(raw_specs, str) and raw_specs.strip():
        try:
            parsed = json.loads(raw_specs)
            if isinstance(parsed, dict):
                return parsed
        except Exception:
            pass
    return {}


def get_item_lock_mode(item: Dict[str, object] | None) -> str:
    """Retorna 'inherit', 'locked' ou 'unlocked' para um item específico."""
    if not item:
        return "inherit"
    specs = _parse_specs_dict(item.get("specs_json"))
    mode = str(specs.get("price_lock_mode") or "inherit").strip().lower()
    return mode if mode in ("inherit", "locked", "unlocked") else "inherit"


def is_item_price_locked(channel: str, item: Dict[str, object] | None) -> bool:
    """Resolve a trava efetiva do produto: individual (locked/unlocked) sobrepõe a do canal."""
    if not item:
        return False
    mode = get_item_lock_mode(item)
    if mode == "locked":
        return True
    if mode == "unlocked":
        return False
    return is_channel_price_locked(channel) and is_model_synced_with_sheet(channel, str(item.get("name") or ""))


def set_item_price_lock_mode(channel: str, item_id: int, mode: str) -> Dict[str, object]:
    """Atualiza specs_json['price_lock_mode'] de um produto específico em outlet_items ou atacado_items."""
    import json
    from database import db

    ch = (channel or "").strip().lower()
    if ch not in ("outlet", "atacado"):
        raise ValueError(f"Canal inválido: {channel}")
    clean_mode = (mode or "inherit").strip().lower()
    if clean_mode not in ("inherit", "locked", "unlocked"):
        raise ValueError(f"Modo inválido: {mode}")

    table = "outlet_items" if ch == "outlet" else "atacado_items"
    with db() as conn:
        is_pg = hasattr(conn, "conn") or type(conn).__name__ == "PGConnWrapper"
        ph = "%s" if is_pg else "?"
        row = conn.execute(f"SELECT id, name, specs_json FROM {table} WHERE id = {ph}", (item_id,)).fetchone()
        if not row:
            raise LookupError(f"Produto ID={item_id} não encontrado em {table}.")
        d = dict(row)
        specs = _parse_specs_dict(d.get("specs_json"))
        if clean_mode == "inherit":
            specs.pop("price_lock_mode", None)
        else:
            specs["price_lock_mode"] = clean_mode
        specs_str = json.dumps(specs, ensure_ascii=False)
        conn.execute(
            f"UPDATE {table} SET specs_json = {ph}, updated_at = CURRENT_TIMESTAMP WHERE id = {ph}",
            (specs_str, item_id),
        )
        conn.commit()

    d["specs_json"] = specs
    return {
        "item_id": item_id,
        "name": d.get("name"),
        "mode": clean_mode,
        "effective_locked": is_item_price_locked(ch, d),
    }


def enforce_channel_price_lock(channel: str, data: Dict[str, object], existing: Dict[str, object] | None) -> bool:
    """
    Se a trava efetiva do produto (individual ou canal + planilha) estiver ativa,
    preserva os preços principais do banco (price_outlet, installment_12, installment_18, etc.)
    mantendo editáveis variações extras (color_prices), fotos, estoque e textos.
    """
    if not existing or not is_item_price_locked(channel, existing):
        return False

    for field in ("price_outlet", "installment_12", "installment_18", "installments_text", "price_atacado_plus"):
        if field in existing and field in data:
            data[field] = existing[field]
    return True


def get_channel_admin_lock_context(channel: str, user: Dict[str, object] | None, items: list) -> Dict[str, object]:
    """Retorna flags de permissão Beta, lista de sincronizados e modos individuais por item."""
    from services.user_permission_service import user_has_permission_check
    can_manage = user_has_permission_check(user, "pricing_sheet_lock_control") if user else False
    locked = is_channel_price_locked(channel)
    synced_names = [
        str(i.get("name")) for i in (items or [])
        if i.get("name") and is_model_synced_with_sheet(channel, str(i.get("name")))
    ]
    item_lock_modes = {
        str(i.get("id")): get_item_lock_mode(i)
        for i in (items or [])
        if i.get("id") is not None
    }
    return {
        "can_manage_pricing_locks": can_manage,
        "channel_price_locked": locked,
        "synced_sheet_models": synced_names,
        "item_lock_modes": item_lock_modes,
    }

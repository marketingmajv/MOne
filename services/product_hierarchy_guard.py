"""
M-One Product Hierarchy Guard (services/product_hierarchy_guard.py)
Garante a hierarquia canônica da Central de Produtos (master_products) no topo dos canais:
1. Nenhum produto nasce ou vaza diretamente nos canais (Outlet, Atacado, Showroom).
2. A Central define EM QUAIS CANAIS o produto é permitido (sync_outlet, sync_atacado, sync_showroom).
3. Cada canal preserva autonomia sobre seu status interno (active/inactive), preços e estoque.
"""

from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional, Tuple

from database import db

logger = logging.getLogger(__name__)

CHANNEL_FIELD_MAP = {
    "outlet": "sync_outlet",
    "atacado": "sync_atacado",
    "showroom": "sync_showroom",
}

SLUG_ALIASES = {
    "v8-mini-ultra": "v8-mini",
    "v8-mini": "v8-mini-ultra",
}


def _norm_text(val: Any) -> str:
    txt = str(val or "").strip().lower()
    return re.sub(r"\s+", " ", txt)


def _norm_slug(val: Any) -> str:
    return str(val or "").strip().lower()


def _compact(val: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", str(val or "").lower())


def get_master_channel_rules() -> Dict[str, Dict[str, Dict[str, Any]]]:
    """Carrega regras de elegibilidade por canal diretamente da Central de Produtos."""
    from services.product_hub_service import ensure_master_products_schema

    ensure_master_products_schema()
    by_slug: Dict[str, Dict[str, Any]] = {}
    by_name: Dict[str, Dict[str, Any]] = {}
    by_compact: Dict[str, Dict[str, Any]] = {}

    with db() as conn:
        rows = conn.execute(
            "SELECT id, slug, name, status, sync_outlet, sync_atacado, sync_showroom FROM master_products"
        ).fetchall()

    for r in rows:
        row = dict(r) if isinstance(r, dict) or hasattr(r, "keys") else {
            "id": r[0],
            "slug": r[1],
            "name": r[2],
            "status": r[3],
            "sync_outlet": r[4],
            "sync_atacado": r[5],
            "sync_showroom": r[6],
        }
        rule = {
            "id": row["id"],
            "slug": _norm_slug(row.get("slug")),
            "name": _norm_text(row.get("name")),
            "status": _norm_text(row.get("status") or "active"),
            "sync_outlet": True if row.get("sync_outlet") is None else bool(row.get("sync_outlet")),
            "sync_atacado": True if row.get("sync_atacado") is None else bool(row.get("sync_atacado")),
            "sync_showroom": True if row.get("sync_showroom") is None else bool(row.get("sync_showroom")),
        }
        if rule["slug"]:
            by_slug[rule["slug"]] = rule
            by_compact[_compact(rule["slug"])] = rule
        if rule["name"]:
            by_name[rule["name"]] = rule
            by_compact[_compact(rule["name"])] = rule

    return {"by_slug": by_slug, "by_name": by_name, "by_compact": by_compact}


def find_master_rule(
    slug: str = "",
    name: str = "",
    rules: Optional[Dict[str, Dict[str, Dict[str, Any]]]] = None,
) -> Optional[Dict[str, Any]]:
    """Localiza a regra do produto mestre por slug, alias conhecido ou nome normalizado."""
    cache = rules or get_master_channel_rules()
    by_slug = cache["by_slug"]
    by_name = cache["by_name"]
    by_compact = cache.get("by_compact", {})

    s = _norm_slug(slug)
    if s:
        if s in by_slug:
            return by_slug[s]
        alias = SLUG_ALIASES.get(s)
        if alias and alias in by_slug:
            return by_slug[alias]
        cs = _compact(s)
        if cs in by_compact:
            return by_compact[cs]

    n = _norm_text(name)
    if n:
        if n in by_name:
            return by_name[n]
        cn = _compact(n)
        if cn in by_compact:
            return by_compact[cn]
    return None


def is_allowed_in_channel(
    channel: str,
    slug: str = "",
    name: str = "",
    rules: Optional[Dict[str, Dict[str, Dict[str, Any]]]] = None,
) -> bool:
    """Retorna True somente se o produto existir na Central e tiver o canal habilitado."""
    field = CHANNEL_FIELD_MAP.get(channel)
    if not field:
        return False
    rule = find_master_rule(slug=slug, name=name, rules=rules)
    if not rule or rule.get("status") == "discontinued":
        return False
    return bool(rule.get(field, False))


def filter_discontinued_products(rows: List[Any]) -> List[Any]:
    """Oculta da listagem padrão de /products os modelos marcados como 'discontinued' na Central."""
    if not rows:
        return []
    rules = get_master_channel_rules()
    filtered = []
    for r in rows:
        d = dict(r) if not isinstance(r, dict) else r
        rule = find_master_rule(slug=d.get("slug") or "", name=d.get("name") or "", rules=rules)
        if rule and rule.get("status") == "discontinued":
            continue
        filtered.append(r)
    return filtered


def filter_channel_items(channel: str, items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Filtra itens de vitrine pública mantendo apenas produtos autorizados pela Central."""
    if not items:
        return []
    rules = get_master_channel_rules()
    filtered: List[Dict[str, Any]] = []
    for item in items:
        slug = item.get("slug") or ""
        name = item.get("name") or item.get("modelo") or ""
        if is_allowed_in_channel(channel, slug=slug, name=name, rules=rules):
            filtered.append(item)
    return filtered


def validate_channel_write(
    channel: str,
    slug: str = "",
    name: str = "",
    is_create: bool = False,
) -> Tuple[bool, str]:
    """Valida criação/edição em um canal contra a hierarquia da Central de Produtos."""
    if is_create:
        return (
            False,
            "Hierarquia M-One: todo novo produto deve ser cadastrado na Central de Produtos (/admin/central-produtos) antes de ir para os canais.",
        )

    rule = find_master_rule(slug=slug, name=name)
    if not rule:
        return (
            False,
            "Produto sem vínculo com a Central de Produtos (/admin/central-produtos). Cadastre-o na Central antes de publicar ou editar neste canal.",
        )

    field = CHANNEL_FIELD_MAP.get(channel)
    if field and not rule.get(field, False):
        return (
            False,
            f"O canal '{channel.title()}' não está habilitado para este produto na Central de Produtos (/admin/central-produtos).",
        )
    return True, ""


def _fetch_product_pricing_hints(
    conn: Any,
    slug: str,
    name: str,
    channel: str = "outlet",
    existing_row: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Busca preços na Planilha de Preços oficial e faz fallback para canal/tabela products."""
    hints: Dict[str, Any] = {
        "price_original": float((existing_row or {}).get("price_original") or 0),
        "price_outlet": float((existing_row or {}).get("price_outlet") or 0),
        "installment_12": float((existing_row or {}).get("installment_12") or 0),
        "installment_18": float((existing_row or {}).get("installment_18") or 0),
        "stock_qty": int((existing_row or {}).get("stock_qty") or 1),
        "location": str((existing_row or {}).get("location") or ("GALPÃO MAJ NOVO" if channel == "outlet" else "GALPÃO MAJ")),
        "sheet_found": False,
        "sheet_model": "",
        "sheet_error": False,
    }

    # 1. Consulta direta na Planilha de Preços oficial
    try:
        from services.pricing_sheet_sync_service import lookup_channel_price_hints_from_sheet

        sheet_res = lookup_channel_price_hints_from_sheet(slug, name, channel=channel)
        hints.update(sheet_res)
    except Exception as ex:
        logger.warning("Falha ao consultar Planilha de Preços para %s (%s): %s", name, channel, ex)
        hints["sheet_error"] = True

    # 2. Fallback na tabela products se ainda não houver preço
    if not hints["sheet_found"] and hints["price_outlet"] <= 0:
        try:
            row = conn.execute(
                "SELECT price, installment_12x, installment_18x FROM products WHERE lower(name) = lower(%s) LIMIT 1",
                (name,),
            ).fetchone()
            if row:
                rd = dict(row) if isinstance(row, dict) or hasattr(row, "keys") else {
                    "price": row[0], "installment_12x": row[1], "installment_18x": row[2]
                }
                p = float(rd.get("price") or 0)
                hints["price_original"] = p
                hints["price_outlet"] = p
                hints["installment_12"] = float(rd.get("installment_12x") or 0)
                hints["installment_18"] = float(rd.get("installment_18x") or 0)
        except Exception:
            pass
    return hints


def toggle_master_product_channel(
    product_id: int,
    channel: str,
    enabled: Optional[bool] = None,
    channel_config: Optional[Dict[str, Any]] = None,
    require_config_if_missing: bool = False,
) -> Dict[str, Any]:
    """Liga ou desliga um canal na Central de Produtos E cria/ativa o produto no canal."""
    ch = (channel or "").strip().lower()
    field = CHANNEL_FIELD_MAP.get(ch)
    if not field:
        raise ValueError(f"Canal inválido: {channel}")

    from services.product_hub_service import ensure_master_products_schema
    import json

    ensure_master_products_schema()
    with db() as conn:
        row = conn.execute(
            f"SELECT * FROM master_products WHERE id = %s",
            (product_id,),
        ).fetchone()
        if not row:
            raise ValueError("Produto mestre não encontrado.")
        row_d = dict(row) if isinstance(row, dict) or hasattr(row, "keys") else {}
        current_val = True if row_d.get(field) is None else bool(row_d.get(field))
        new_val = (not current_val) if enabled is None else bool(enabled)
        slug = (row_d.get("slug") or "").strip().lower()
        name = row_d.get("name") or ""
        category = row_d.get("category") or "Mobilidade Elétrica"
        img_main = row_d.get("image_main") or ""
        raw_gal = row_d.get("images_gallery")
        gallery_str = raw_gal if isinstance(raw_gal, str) else json.dumps(raw_gal or [], ensure_ascii=False)
        raw_specs = row_d.get("specs_json")
        specs_str = raw_specs if isinstance(raw_specs, str) else json.dumps(raw_specs or {}, ensure_ascii=False)

        target_status = "active" if new_val else "inactive"
        if ch == "outlet":
            ou_row = conn.execute(
                "SELECT id, price_original, price_outlet, installment_12, installment_18, stock_qty, location FROM outlet_items WHERE slug = %s OR name = %s LIMIT 1",
                (slug, name),
            ).fetchone()
            ou_dict = dict(ou_row) if (ou_row and (isinstance(ou_row, dict) or hasattr(ou_row, "keys"))) else None
            ou_id = ou_dict["id"] if ou_dict else (ou_row[0] if ou_row else None)

            if new_val and require_config_if_missing and not channel_config:
                hints = _fetch_product_pricing_hints(conn, slug, name, channel="outlet", existing_row=ou_dict)
                return {
                    "success": False,
                    "needs_config": True,
                    "channel": "outlet",
                    "product_id": product_id,
                    "product_name": name,
                    "hints": hints,
                }

            if channel_config:
                p_orig = float(channel_config.get("price_original") or 0)
                p_out = float(channel_config.get("price_outlet") or 0)
                if p_out <= 0:
                    raise ValueError("Informe um preço de venda válido (> 0) para liberar no Varejo.")
                inst12 = float(channel_config.get("installment_12") or 0)
                inst18 = float(channel_config.get("installment_18") or 0)
                qty = max(0, int(channel_config.get("stock_qty") or 0))
                loc = (channel_config.get("location") or "GALPÃO MAJ NOVO").strip()
                if ou_id:
                    conn.execute(
                        """
                        UPDATE outlet_items
                        SET status = %s, price_original = %s, price_outlet = %s,
                            installment_12 = %s, installment_18 = %s, stock_qty = %s,
                            location = %s, updated_at = CURRENT_TIMESTAMP
                        WHERE id = %s
                        """,
                        (target_status, p_orig, p_out, inst12, inst18, qty, loc, ou_id),
                    )
                else:
                    conn.execute(
                        """
                        INSERT INTO outlet_items (
                            slug, name, category, price_original, price_outlet,
                            installment_12, installment_18, stock_qty, location,
                            specs_json, description, image_main, images_gallery, status
                        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        """,
                        (
                            slug, name, category, p_orig, p_out, inst12, inst18, qty, loc,
                            specs_str, row_d.get("copy_outlet") or "", img_main, gallery_str, target_status,
                        ),
                    )
            elif ou_id:
                conn.execute(
                    "UPDATE outlet_items SET status = %s, updated_at = CURRENT_TIMESTAMP WHERE id = %s",
                    (target_status, ou_id),
                )
            elif new_val:
                hints = _fetch_product_pricing_hints(conn, slug, name)
                conn.execute(
                    """
                    INSERT INTO outlet_items (
                        slug, name, category, price_original, price_outlet,
                        installment_12, installment_18, stock_qty, location,
                        specs_json, description, image_main, images_gallery, status
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        slug, name, category, hints["price_original"], hints["price_outlet"],
                        hints["installment_12"], hints["installment_18"], 1, "GALPÃO MAJ NOVO",
                        specs_str, row_d.get("copy_outlet") or "", img_main, gallery_str, target_status,
                    ),
                )

        elif ch == "atacado":
            at_slug = "v8-mini-ultra" if slug == "v8-mini" else slug
            gp_alt = "gp1000" if slug == "gp-1000" else at_slug
            at_row = conn.execute(
                "SELECT id, price_original, price_outlet, installment_12, installment_18, stock_qty, location FROM atacado_items WHERE slug = %s OR slug = %s OR slug = %s OR name = %s LIMIT 1",
                (at_slug, gp_alt, slug, name),
            ).fetchone()
            at_dict = dict(at_row) if (at_row and (isinstance(at_row, dict) or hasattr(at_row, "keys"))) else None
            at_id = at_dict["id"] if at_dict else (at_row[0] if at_row else None)

            if new_val and require_config_if_missing and not channel_config:
                hints = _fetch_product_pricing_hints(conn, slug, name, channel="atacado", existing_row=at_dict)
                return {
                    "success": False,
                    "needs_config": True,
                    "channel": "atacado",
                    "product_id": product_id,
                    "product_name": name,
                    "hints": hints,
                }

            if channel_config:
                p_orig = float(channel_config.get("price_original") or 0)
                p_out = float(channel_config.get("price_outlet") or 0)
                if p_out <= 0:
                    raise ValueError("Informe um preço de atacado válido (> 0) para liberar no canal.")
                inst12 = float(channel_config.get("installment_12") or 0)
                inst18 = float(channel_config.get("installment_18") or 0)
                qty = max(0, int(channel_config.get("stock_qty") or 0))
                loc = (channel_config.get("location") or "GALPÃO MAJ").strip()
                if at_id:
                    conn.execute(
                        """
                        UPDATE atacado_items
                        SET status = %s, price_original = %s, price_outlet = %s,
                            installment_12 = %s, installment_18 = %s, stock_qty = %s,
                            location = %s, updated_at = CURRENT_TIMESTAMP
                        WHERE id = %s
                        """,
                        (target_status, p_orig, p_out, inst12, inst18, qty, loc, at_id),
                    )
                else:
                    conn.execute(
                        """
                        INSERT INTO atacado_items (
                            slug, name, category, price_original, price_outlet,
                            installment_12, installment_18, stock_qty, location,
                            specs_json, description, image_main, images_gallery, status
                        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        """,
                        (
                            at_slug, name, category, p_orig, p_out, inst12, inst18, qty, loc,
                            specs_str, row_d.get("copy_atacado") or "", img_main, gallery_str, target_status,
                        ),
                    )
            elif at_id:
                conn.execute(
                    "UPDATE atacado_items SET status = %s, updated_at = CURRENT_TIMESTAMP WHERE id = %s",
                    (target_status, at_id),
                )
            elif new_val:
                hints = _fetch_product_pricing_hints(conn, slug, name)
                conn.execute(
                    """
                    INSERT INTO atacado_items (
                        slug, name, category, price_original, price_outlet,
                        installment_12, installment_18, stock_qty, location,
                        specs_json, description, image_main, images_gallery, status
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        at_slug, name, category, hints["price_original"], hints["price_outlet"],
                        hints["installment_12"], hints["installment_18"], 1, "GALPÃO MAJ",
                        specs_str, row_d.get("copy_atacado") or "", img_main, gallery_str, target_status,
                    ),
                )

        conn.execute(
            f"UPDATE master_products SET {field} = %s, updated_at = CURRENT_TIMESTAMP WHERE id = %s",
            (new_val, product_id),
        )
        conn.commit()

    if ch == "showroom":
        from services.maj_models_sync_service import set_model_active_status
        from services.showroom_crud_service import load_model_overrides, save_model_overrides

        overrides = load_model_overrides()
        if slug in overrides and isinstance(overrides[slug], dict):
            overrides[slug]["is_active"] = new_val
        else:
            overrides[slug] = {"slug": slug, "modelo": name, "is_active": new_val}
        save_model_overrides(overrides)
        set_model_active_status(slug, new_val)

    return {
        "success": True,
        "product_id": product_id,
        "name": name,
        "channel": ch,
        "enabled": new_val,
    }


def set_master_product_discontinued(product_id: int, discontinued: bool = True) -> Dict[str, Any]:
    """Marca um produto como Descontinuado (desligando os 3 canais) ou Reativa para Em Linha."""
    from services.product_hub_service import ensure_master_products_schema

    ensure_master_products_schema()
    if discontinued:
        for ch in ("showroom", "atacado", "outlet"):
            toggle_master_product_channel(product_id=product_id, channel=ch, enabled=False)
        new_status = "discontinued"
    else:
        new_status = "active"

    with db() as conn:
        row = conn.execute("SELECT id, name FROM master_products WHERE id = %s", (product_id,)).fetchone()
        if not row:
            raise ValueError("Produto mestre não encontrado.")
        name = row["name"] if isinstance(row, dict) or hasattr(row, "keys") else row[1]
        conn.execute(
            "UPDATE master_products SET status = %s, updated_at = CURRENT_TIMESTAMP WHERE id = %s",
            (new_status, product_id),
        )
        conn.commit()
    return {"success": True, "product_id": product_id, "name": name, "status": new_status}

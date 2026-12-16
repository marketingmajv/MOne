"""
M-One Product Hub Propagation Engine (services/product_hub_propagation.py)
Motor de redistribuição e propagação tripartite (Central Mestre -> Outlet, Atacado, Showroom).
Garante sincronização canônica de Fichas Técnicas, Copys e Galerias sem reset de banco.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any, Dict, List, Optional

from database import db

logger = logging.getLogger(__name__)


def _norm_key(val: str) -> str:
    """Normaliza slug/nome removendo hífens, underscores e espaços para match resiliente."""
    return re.sub(r"[-_\s]+", "", (val or "").strip().lower())


def _find_channel_row(conn: Any, table: str, slugs: List[str], name: str) -> Optional[Dict[str, Any]]:
    """Localiza registro no canal por slug exato, nome ou chave normalizada (ex: gp-1000 <-> gp1000)."""
    norm_targets = {_norm_key(s) for s in slugs if s}
    if name:
        norm_targets.add(_norm_key(name))
    rows = run_exec(conn, f"SELECT id, slug, name, specs_json, stock_qty FROM {table}").fetchall()
    for r in rows:
        d = dict(r) if not isinstance(r, dict) else r
        if (d.get("slug") or "") in slugs or (d.get("name") or "").strip().lower() == (name or "").strip().lower():
            return d
    for r in rows:
        d = dict(r) if not isinstance(r, dict) else r
        if _norm_key(d.get("slug") or "") in norm_targets or _norm_key(d.get("name") or "") in norm_targets:
            return d
    return None


def run_exec(conn: Any, sql: str, params: tuple = ()) -> Any:
    is_pg = hasattr(conn, "conn") or type(conn).__name__ == "PGConnWrapper"
    if is_pg and "?" in sql:
        sql = sql.replace("?", "%s")
    return conn.execute(sql, params)


def propagate_product_to_channels(
    identifier: Any,
    sync_showroom: bool = True,
    get_master_fn: Optional[Any] = None
) -> Dict[str, Any]:
    """
    Propaga a Ficha Técnica Ouro, Copys Contextuais e Galeria de Fotos do Produto Mestre
    para os canais de Atacado B2B, Varejo Outlet e Showroom.
    """
    if get_master_fn:
        prod = get_master_fn(identifier)
    else:
        from services.product_hub_service import get_master_product_by_id_or_slug
        prod = get_master_product_by_id_or_slug(identifier)

    if not prod:
        return {"success": False, "error": "Produto mestre não encontrado"}

    slug = prod["slug"]
    specs = prod.get("specs_json") or {}
    copy_at = (prod.get("copy_atacado") or "").strip()
    copy_ou = (prod.get("copy_outlet") or "").strip()
    copy_sh = (prod.get("copy_showroom") or "").strip()
    img_main = prod.get("image_main") or ""

    gallery = prod.get("images_gallery") or []
    if not isinstance(gallery, str):
        gallery_str = json.dumps(gallery, ensure_ascii=False)
    else:
        gallery_str = gallery

    channels_updated: List[str] = []

    with db() as conn:
        is_discontinued = (prod.get("status") == "discontinued")

        # 1. Propagação para o Outlet MAJ B2C
        if prod.get("sync_outlet") is not False:
            ou_row = _find_channel_row(conn, "outlet_items", [slug], prod["name"])
            if ou_row:
                ou_id = ou_row["id"]
                curr_specs = ou_row.get("specs_json")
                if isinstance(curr_specs, str):
                    try:
                        curr_specs = json.loads(curr_specs)
                    except Exception:
                        curr_specs = {}
                elif not isinstance(curr_specs, dict):
                    curr_specs = {}

                merged_specs = dict(specs)
                if "color_prices" in curr_specs:
                    merged_specs["color_prices"] = curr_specs["color_prices"]

                update_fields = ["name = ?", "specs_json = ?", "updated_at = CURRENT_TIMESTAMP"]
                params = [prod["name"], json.dumps(merged_specs, ensure_ascii=False)]

                if prod.get("sync_outlet") is True and not is_discontinued:
                    update_fields.append("status = ?")
                    params.append("active")
                    if int(ou_row.get("stock_qty") or 0) <= 0:
                        update_fields.append("show_on_demand = ?")
                        params.append(True)

                if copy_ou:
                    update_fields.append("description = ?")
                    params.append(copy_ou)

                if img_main:
                    update_fields.append("image_main = ?")
                    params.append(img_main)

                if gallery and len(gallery) > 0:
                    update_fields.append("images_gallery = ?")
                    params.append(gallery_str)

                hidden_colors = (specs or {}).get("hidden_colors") if isinstance(specs, dict) else []
                if prod.get("colors") or hidden_colors:
                    update_fields.append("color = ?")
                    params.append(prod.get("colors") or "")

                params.append(ou_id)
                run_exec(conn, f"UPDATE outlet_items SET {', '.join(update_fields)} WHERE id = ?", tuple(params))
                channels_updated.append("Outlet")
            else:
                # Cria novo item no Outlet Varejo se não existir
                ou_stock = int(prod.get("outlet_stock_qty") or 0)
                ou_active = bool(prod.get("sync_outlet") is True and not is_discontinued)
                run_exec(conn, """
                    INSERT INTO outlet_items (slug, name, category, price_original, price_outlet, specs_json, description, image_main, images_gallery, status, stock_qty, show_on_demand, location, color)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    slug,
                    prod["name"],
                    prod.get("category") or "Mobilidade Elétrica",
                    prod.get("outlet_price_original") or 0,
                    prod.get("outlet_price_outlet") or 0,
                    json.dumps(specs, ensure_ascii=False),
                    copy_ou,
                    img_main,
                    gallery_str,
                    "active" if ou_active else "inactive",
                    ou_stock,
                    bool(ou_active and ou_stock <= 0),
                    "GALPÃO MAJ NOVO",
                    prod.get("colors") or ""
                ))
                channels_updated.append("Outlet (Novo)")

        # 2. Propagação para o MAJ Atacado CNPJ B2B
        if prod.get("sync_atacado") is not False:
            at_slug = "v8-mini-ultra" if slug == "v8-mini" else slug
            at_row = _find_channel_row(conn, "atacado_items", [at_slug, slug], prod["name"])
            if at_row:
                at_id = at_row["id"]
                update_fields = ["name = ?", "specs_json = ?", "updated_at = CURRENT_TIMESTAMP"]
                params = [prod["name"], json.dumps(specs, ensure_ascii=False)]

                if prod.get("sync_atacado") is True and not is_discontinued:
                    update_fields.append("status = ?")
                    params.append("active")
                    if int(at_row.get("stock_qty") or 0) <= 0:
                        update_fields.append("show_on_demand = ?")
                        params.append(True)

                if copy_at:
                    update_fields.append("description = ?")
                    params.append(copy_at)

                if img_main:
                    update_fields.append("image_main = ?")
                    params.append(img_main)

                if gallery and len(gallery) > 0:
                    update_fields.append("images_gallery = ?")
                    params.append(gallery_str)

                hidden_colors = (specs or {}).get("hidden_colors") if isinstance(specs, dict) else []
                if prod.get("colors") or hidden_colors:
                    update_fields.append("color = ?")
                    params.append(prod.get("colors") or "")

                params.append(at_id)
                run_exec(conn, f"UPDATE atacado_items SET {', '.join(update_fields)} WHERE id = ?", tuple(params))
                channels_updated.append("Atacado B2B")
            else:
                # Cria novo item no Atacado B2B se não existir
                at_stock = int(prod.get("atacado_stock_qty") or 0)
                at_active = bool(prod.get("sync_atacado") is True and not is_discontinued)
                run_exec(conn, """
                    INSERT INTO atacado_items (slug, name, category, price_original, price_outlet, price_atacado_plus, specs_json, description, image_main, images_gallery, status, stock_qty, show_on_demand, badge, location, color)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    at_slug,
                    prod["name"],
                    prod.get("category") or "Atacado CNPJ",
                    prod.get("atacado_price_original") or 0,
                    prod.get("atacado_price") or 0,
                    prod.get("atacado_price_plus") or 0,
                    json.dumps(specs, ensure_ascii=False),
                    copy_at,
                    img_main,
                    gallery_str,
                    "active" if at_active else (prod.get("status") or "inactive"),
                    at_stock,
                    bool(at_active and at_stock <= 0),
                    "EXCLUSIVO CNPJ",
                    "GALPÃO M-ONE / GALPÃO MAJ NOVO",
                    prod.get("colors") or ""
                ))
                channels_updated.append("Atacado B2B (Novo)")

        try:
            conn.commit()
        except Exception:
            pass

    # 3. Propagação para o Showroom & Modelos
    if sync_showroom and (prod.get("sync_showroom") is not False):
        try:
            from services.showroom_crud_service import load_model_overrides, save_model_overrides
            overrides = load_model_overrides()
            sh_ovr = overrides.get(slug, {}) if isinstance(overrides.get(slug), dict) else {}
            if copy_sh:
                sh_ovr["descricao_livre"] = copy_sh
            if prod.get("banner_widescreen"):
                sh_ovr["banner_image"] = prod["banner_widescreen"]
                sh_ovr["promo_banner_image"] = prod["banner_widescreen"]
            if img_main:
                sh_ovr["display_image"] = img_main

            metrics = sh_ovr.get("metrics", {}) if isinstance(sh_ovr.get("metrics"), dict) else {}
            if specs.get("Motor"):
                metrics["potencia_nominal_w"] = str(specs["Motor"])
            if specs.get("Velocidade Máxima"):
                metrics["velocidade_max_kmh"] = str(specs["Velocidade Máxima"])
            if specs.get("Autonomia"):
                metrics["autonomia_conservadora_km"] = str(specs["Autonomia"])
                metrics["autonomia_maxima_km"] = str(specs["Autonomia"])
            if specs.get("Bateria"):
                metrics["voltagem_v"] = str(specs["Bateria"])
            if specs.get("Carga Máxima"):
                metrics["carga_maxima_kg"] = str(specs["Carga Máxima"])
            if specs.get("Freios"):
                metrics["freios"] = str(specs["Freios"])
            if specs.get("Diferencial"):
                metrics["diferencial"] = str(specs["Diferencial"])
            if metrics:
                sh_ovr["metrics"] = metrics

            overrides[slug] = sh_ovr
            save_model_overrides(overrides)
            channels_updated.append("Showroom")
        except Exception as e:
            logger.warning("Aviso ao propagar para o Showroom (%s): %s", slug, e)

    return {
        "success": True,
        "product": prod["name"],
        "channels_updated": channels_updated,
        "specs_propagated": list(specs.keys())
    }


def propagate_all_products_to_channels() -> Dict[str, Any]:
    """Redistribui em massa todos os produtos mestre ativos para os canais."""
    from services.product_hub_service import get_all_master_products
    products = get_all_master_products()
    count = 0
    details = []

    try:
        from services.showroom_crud_service import load_model_overrides, save_model_overrides
        overrides = load_model_overrides()
    except Exception:
        overrides = {}

    for p in products:
        if p.get("status") == "active":
            slug = p["slug"]
            specs = p.get("specs_json") or {}
            res = propagate_product_to_channels(p["id"], sync_showroom=False)
            if res.get("success"):
                count += 1
                chans = list(res.get("channels_updated", []))

                if overrides is not None:
                    sh_ovr = overrides.get(slug, {}) if isinstance(overrides.get(slug), dict) else {}
                    if p.get("copy_showroom"):
                        sh_ovr["descricao_livre"] = p["copy_showroom"].strip()
                    if p.get("banner_widescreen"):
                        sh_ovr["banner_image"] = p["banner_widescreen"]
                        sh_ovr["promo_banner_image"] = p["banner_widescreen"]
                    if p.get("image_main"):
                        sh_ovr["display_image"] = p["image_main"]

                    metrics = sh_ovr.get("metrics", {}) if isinstance(sh_ovr.get("metrics"), dict) else {}
                    if specs.get("Motor"):
                        metrics["potencia_nominal_w"] = str(specs["Motor"])
                    if specs.get("Velocidade Máxima"):
                        metrics["velocidade_max_kmh"] = str(specs["Velocidade Máxima"])
                    if specs.get("Autonomia"):
                        metrics["autonomia_conservadora_km"] = str(specs["Autonomia"])
                        metrics["autonomia_maxima_km"] = str(specs["Autonomia"])
                    if specs.get("Bateria"):
                        metrics["voltagem_v"] = str(specs["Bateria"])
                    if specs.get("Carga Máxima"):
                        metrics["carga_maxima_kg"] = str(specs["Carga Máxima"])
                    if specs.get("Freios"):
                        metrics["freios"] = str(specs["Freios"])
                    if specs.get("Diferencial"):
                        metrics["diferencial"] = str(specs["Diferencial"])
                    if metrics:
                        sh_ovr["metrics"] = metrics
                    overrides[slug] = sh_ovr
                    chans.append("Showroom")

                details.append(f"{p['name']} ({', '.join(chans)})")

    if overrides:
        try:
            from services.showroom_crud_service import save_model_overrides
            save_model_overrides(overrides)
        except Exception as e:
            logger.warning("Aviso ao salvar overrides em massa para o Showroom: %s", e)

    return {
        "success": True,
        "total_propagated": count,
        "details": details
    }


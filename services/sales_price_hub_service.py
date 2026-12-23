"""
M-One Sales Price Hub Service (services/sales_price_hub_service.py)
Agregador somente-leitura de preços, estoque e tendências para a Página de Consulta dos Vendedores.
Sigilo estrito: nunca expõe custos de importação ou margens internas.
"""

from __future__ import annotations

from typing import Any, Dict, List

from database import db
from services.atacado_service import ensure_atacado_schema, get_all_atacado_items
from services.outlet_service import ensure_outlet_schema, get_all_outlet_items
from services.price_history_service import ensure_price_history_schema
from services.product_hierarchy_guard import filter_channel_items
from services.campaign_thumb_service import enrich_items_with_effective_thumbs


def _norm_key(name: str) -> str:
    cleaned = (name or "").upper().replace("MAJ", "").strip()
    return "".join(ch for ch in cleaned if ch.isalnum())


def _load_price_trends() -> Dict[tuple, Dict[str, Any]]:
    """Carrega primeira e última cotação de cada (channel, item_id) em product_price_history."""
    ensure_price_history_schema()
    trends: Dict[tuple, Dict[str, Any]] = {}
    with db() as conn:
        rows = conn.execute(
            """
            SELECT channel, item_id, price_outlet, created_at, id
            FROM product_price_history
            ORDER BY channel ASC, item_id ASC, created_at ASC, id ASC
            """
        ).fetchall()

    grouped: Dict[tuple, List[float]] = {}
    for r in rows:
        d = dict(r)
        key = (d["channel"], int(d["item_id"]))
        p = float(d.get("price_outlet") or 0)
        if p > 0:
            grouped.setdefault(key, []).append(p)

    for key, prices in grouped.items():
        first_p = prices[0]
        last_p = prices[-1]
        var_pct = round(((last_p - first_p) / first_p) * 100, 2) if first_p > 0 else 0.0
        trends[key] = {
            "first_price": first_p,
            "current_price": last_p,
            "variation_percent": var_pct,
            "events_count": len(prices),
        }
    return trends


def get_sales_price_hub_data() -> Dict[str, Any]:
    """Retorna catálogos Atacado, Varejo e Comparador Lado a Lado para consulta de vendedores."""
    ensure_atacado_schema()
    ensure_outlet_schema()
    trends = _load_price_trends()

    raw_atk = filter_channel_items(
        "atacado",
        enrich_items_with_effective_thumbs(get_all_atacado_items(status="active"), channel="atacado"),
    )
    raw_out = filter_channel_items(
        "outlet",
        enrich_items_with_effective_thumbs(get_all_outlet_items(status="active"), channel="outlet"),
    )

    atacado_list: List[Dict[str, Any]] = []
    for item in raw_atk:
        iid = int(item["id"])
        p_base = round(float(item.get("price_outlet") or 0), 2)
        tr = trends.get(("atacado", iid), {})
        atacado_list.append({
            "id": iid,
            "channel": "atacado",
            "name": item.get("name") or "",
            "slug": item.get("slug") or "",
            "category": item.get("category") or "Atacado CNPJ",
            "color": item.get("color") or "",
            "stock_qty": int(item.get("stock_qty") or 0),
            "show_on_demand": bool(item.get("show_on_demand")),
            "price_outlet": p_base,
            "price_tier_2": round(max(0.0, p_base - 100.0), 2) if p_base > 0 else 0.0,
            "price_tier_3": round(max(0.0, p_base - 200.0), 2) if p_base > 0 else 0.0,
            "price_original": round(float(item.get("price_original") or 0), 2),
            "image_main": item.get("image_main") or "/static/logo.png",
            "trend_pct": tr.get("variation_percent", 0.0),
            "events_count": tr.get("events_count", 0),
        })

    outlet_list: List[Dict[str, Any]] = []
    for item in raw_out:
        iid = int(item["id"])
        p_pix = round(float(item.get("price_outlet") or 0), 2)
        tr = trends.get(("outlet", iid), {})
        outlet_list.append({
            "id": iid,
            "channel": "outlet",
            "name": item.get("name") or "",
            "slug": item.get("slug") or "",
            "category": item.get("category") or "Mobilidade Elétrica",
            "color": item.get("color") or "",
            "stock_qty": int(item.get("stock_qty") or 0),
            "show_on_demand": bool(item.get("show_on_demand")),
            "price_outlet": p_pix,
            "price_original": round(float(item.get("price_original") or 0), 2),
            "installment_12": round(float(item.get("installment_12") or 0), 2),
            "installment_18": round(float(item.get("installment_18") or 0), 2),
            "assembly_optional": bool(item.get("assembly_optional", True)),
            "assembly_fee": round(float(item.get("assembly_fee") or 300.0), 2),
            "image_main": item.get("image_main") or "/static/logo.png",
            "trend_pct": tr.get("variation_percent", 0.0),
            "events_count": tr.get("events_count", 0),
        })

    # Comparador Lado a Lado (Atacado vs Varejo por modelo normalizado)
    comp_map: Dict[str, Dict[str, Any]] = {}
    for a in atacado_list:
        k = _norm_key(a["name"])
        comp_map[k] = {
            "key": k,
            "name": a["name"],
            "category": a["category"],
            "image_main": a["image_main"],
            "atacado": a,
            "outlet": None,
        }
    for o in outlet_list:
        k = _norm_key(o["name"])
        if k in comp_map:
            comp_map[k]["outlet"] = o
            if (not comp_map[k]["image_main"] or comp_map[k]["image_main"] == "/static/logo.png") and o["image_main"]:
                comp_map[k]["image_main"] = o["image_main"]
        else:
            comp_map[k] = {
                "key": k,
                "name": o["name"],
                "category": o["category"],
                "image_main": o["image_main"],
                "atacado": None,
                "outlet": o,
            }

    comparison_list = sorted(comp_map.values(), key=lambda x: x["name"].lower())
    categories = sorted({x["category"] for x in atacado_list + outlet_list if x.get("category")})

    return {
        "atacado": atacado_list,
        "outlet": outlet_list,
        "comparison": comparison_list,
        "categories": categories,
    }

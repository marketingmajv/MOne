"""
M-One Pricing Sheet Sync Service (services/pricing_sheet_sync_service.py)
Sincroniza preços oficiais da Planilha de Preços e Taxas de Cartões (Google Sheets)
para os canais Outlet (aba Varejopromoção) e Atacado (aba Atacado), com leitura
dinâmica por cabeçalho e auditoria de discrepâncias em tempo real.
"""

from __future__ import annotations

import io
import logging
import re
import unicodedata
import urllib.request
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

import openpyxl

from database import db

logger = logging.getLogger(__name__)

PRICES_SHEET_ID = "1xtZaD2vxOj1NwvQ3CFBJJcONh_TL5AtVKjftNJPUIAc"
PRICES_XLSX_URL = f"https://docs.google.com/spreadsheets/d/{PRICES_SHEET_ID}/export?format=xlsx"


def _norm_text(text: str) -> str:
    s = (text or "").strip().lower()
    s = unicodedata.normalize("NFKD", s).encode("ASCII", "ignore").decode("utf-8")
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return s.strip()


def normalize_outlet_model_name(raw_name: str) -> str:
    """Mapeia nomes da aba Varejopromoção para os nomes canônicos em outlet_items."""
    n = (raw_name or "").strip()
    u = _norm_text(n).upper()
    if u in {"RIDE ON", "RIDEON"}:
        return "RIDE ON"
    if u in {"CLASSIC 1000", "CLASSIC1000"}:
        return "CLASSIC 1000"
    if u in {"M9 PRO", "M9PRO"}:
        return "M9 PRO"
    if u in {"FLOW ONE", "FLOW ON", "FLOWONE"}:
        return "FLOW ONE"
    if u == "NOVA":
        return "NOVA"
    if u.startswith("MAX 12") or u in {"X13", "X 13"}:
        return "MAX 12"
    if u in {"RZ110", "RZ 110"}:
        return "RZ-110"
    if u in {"X15 PRO", "X15PRO"}:
        return "X15 PRO"
    if u == "VITTORIA":
        return "VITTORIA"
    if u in {"DB ZERO", "DBZERO"}:
        return "DB-ZERO"
    if u in {"GP1000", "GP 1000"}:
        return "GP1000"
    if "LIBERTY PLUS" in u:
        return "LIBERTY PLUS"
    return n.upper()


def _parse_num(val: Any) -> float:
    if val is None or isinstance(val, bool):
        return 0.0
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).replace("R$", "").strip()
    if not s or "%" in s:
        return 0.0
    if "," in s and "." in s:
        s = s.replace(".", "").replace(",", ".")
    elif "," in s:
        s = s.replace(",", ".")
    s = re.sub(r"[^\d.]", "", s)
    try:
        return float(s) if s else 0.0
    except ValueError:
        return 0.0


def fetch_pricing_workbook() -> openpyxl.Workbook:
    """Baixa a planilha oficial em formato XLSX (com valores calculados)."""
    req = urllib.request.Request(PRICES_XLSX_URL, headers={"User-Agent": "Mozilla/5.0 (M-One-Pricing-Sync)"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        data = resp.read()
    return openpyxl.load_workbook(io.BytesIO(data), data_only=True)


def _find_sheet(wb: openpyxl.Workbook, candidates: List[str]):
    norm_candidates = [_norm_text(c).replace(" ", "") for c in candidates]
    for name in wb.sheetnames:
        norm_name = _norm_text(name).replace(" ", "")
        if norm_name in norm_candidates or any(c in norm_name for c in norm_candidates):
            return wb[name]
    raise ValueError(f"Aba não encontrada na planilha ({candidates}). Abas disponíveis: {wb.sheetnames}")


def _find_header_row(ws, required_keys: List[str], max_scan: int = 15) -> Tuple[int, Dict[str, int]]:
    for idx, row in enumerate(ws.iter_rows(min_row=1, max_row=max_scan, values_only=True), start=1):
        col_map: Dict[str, int] = {}
        for col_i, cell in enumerate(row):
            if cell is not None and str(cell).strip():
                col_map[_norm_text(str(cell))] = col_i
        if len(col_map) < len(required_keys) + 1:
            continue
        matched_cols = set()
        for req in required_keys:
            for k, col_i in col_map.items():
                if k == req or req in k.split():
                    matched_cols.add((req, col_i))
                    break
        if len({r for r, _ in matched_cols}) == len(required_keys) and len({c for _, c in matched_cols}) == len(required_keys):
            return idx, col_map
    raise ValueError(f"Cabeçalho esperado não encontrado na aba '{ws.title}' (chaves: {required_keys}).")


def _col_val(row: Tuple[Any, ...], col_map: Dict[str, int], *aliases: str) -> Any:
    for alias in aliases:
        norm_a = _norm_text(alias)
        if norm_a in col_map:
            idx = col_map[norm_a]
            return row[idx] if idx < len(row) else None
    for alias in aliases:
        norm_a = _norm_text(alias)
        for k, idx in col_map.items():
            if norm_a in k:
                return row[idx] if idx < len(row) else None
    return None


def parse_atacado_sheet(wb: Optional[openpyxl.Workbook] = None) -> Dict[str, Dict[str, Any]]:
    """Lê a aba 'Atacado' dinamicamente pelo nome das colunas."""
    from services.atacado_service import normalize_model_name

    wb = wb or fetch_pricing_workbook()
    ws = _find_sheet(wb, ["Atacado"])
    header_idx, col_map = _find_header_row(ws, ["modelo", "atacado"])

    prices: Dict[str, Dict[str, Any]] = {}
    for row in ws.iter_rows(min_row=header_idx + 1, values_only=True):
        raw_model = _col_val(row, col_map, "modelo")
        if not raw_model or not str(raw_model).strip():
            continue
        model_str = str(raw_model).strip()
        if _norm_text(model_str).startswith(("valores em", "observac", "total")):
            continue

        model = normalize_model_name(model_str)
        atacado_val = _parse_num(_col_val(row, col_map, "atacado"))
        if atacado_val <= 0:
            continue

        prices[model] = {
            "raw_model": model_str,
            "atacado": round(atacado_val, 2),
            "atacado_plus": round(_parse_num(_col_val(row, col_map, "atacado plus")), 2),
            "sugerido_varejo": round(_parse_num(_col_val(row, col_map, "12x sem juros")), 2),
            "varejo_12x": round(_parse_num(_col_val(row, col_map, "12x sem juros")), 2),
            "varejo_12x_parc": round(_parse_num(_col_val(row, col_map, "12x varejo parcela", "12x varejo")), 2),
            "varejo_18x_parc": round(_parse_num(_col_val(row, col_map, "18x varejo parcela", "18x varejo")), 2),
            "peso": str(_col_val(row, col_map, "peso embalado", "peso") or "").strip(),
            "dimensoes": str(_col_val(row, col_map, "dimensoes", "dimensões") or "").strip(),
        }
    return prices


def parse_varejo_promocao_sheet(wb: Optional[openpyxl.Workbook] = None) -> Dict[str, Dict[str, Any]]:
    """Lê a aba 'Varejopromoção' (Varejo/promoção) dinamicamente pelo nome das colunas."""
    wb = wb or fetch_pricing_workbook()
    ws = _find_sheet(wb, ["Varejopromoção", "Varejo/promoção", "Varejo promocao"])
    header_idx, col_map = _find_header_row(ws, ["modelo", "pix"])

    items: Dict[str, Dict[str, Any]] = {}
    for row in ws.iter_rows(min_row=header_idx + 1, values_only=True):
        raw_model = _col_val(row, col_map, "modelo")
        if not raw_model or not str(raw_model).strip():
            continue
        model_str = str(raw_model).strip()
        low = _norm_text(model_str)
        if low.startswith(("valores em reais", "parcelamento detalhado", "modelo")):
            break

        pix = round(_parse_num(_col_val(row, col_map, "pix")), 2)
        if pix <= 0:
            continue
        base_cartao = round(_parse_num(_col_val(row, col_map, "base cartao", "base cartão")), 2)
        p12 = round(_parse_num(_col_val(row, col_map, "12x")), 2)
        p18 = round(_parse_num(_col_val(row, col_map, "18x")), 2)

        canon = normalize_outlet_model_name(model_str)
        # Se houver variantes de cor para o mesmo modelo (ex: MAX 12 Vermelha / outras cores), preserva menor PIX
        if canon not in items or pix < items[canon]["pix"]:
            items[canon] = {
                "raw_model": model_str,
                "canonical_model": canon,
                "pix": pix,
                "base_cartao": base_cartao,
                "installment_12": p12,
                "installment_18": p18,
            }
    return items


def sync_outlet_prices_from_sheet(wb: Optional[openpyxl.Workbook] = None) -> Dict[str, Any]:
    """
    Atualiza preços (PIX -> price_outlet, 12x -> installment_12, 18x -> installment_18)
    dos modelos existentes em outlet_items a partir da aba Varejopromoção.
    Mantém intactos estoque, fotos, textos e demais modelos fora da aba.
    """
    from services.outlet_service import ensure_outlet_schema, set_outlet_setting
    from services.pricing_lock_service import get_item_lock_mode

    ensure_outlet_schema()
    sheet_items = parse_varejo_promocao_sheet(wb)

    updated: List[Dict[str, Any]] = []
    unchanged: List[str] = []
    skipped_unlocked: List[str] = []
    missing_in_db: List[Dict[str, Any]] = []

    with db() as conn:
        is_pg = hasattr(conn, "conn") or type(conn).__name__ == "PGConnWrapper"
        db_rows = [dict(r) for r in conn.execute("SELECT id, name, slug, price_outlet, price_original, installment_12, installment_18, specs_json FROM outlet_items").fetchall()]
        by_key: Dict[str, Dict[str, Any]] = {}
        for r in db_rows:
            by_key[_norm_text(r["name"])] = r
            by_key[_norm_text(r["slug"]).replace("-", " ")] = r
            by_key[_norm_text(normalize_outlet_model_name(r["name"]))] = r

        for canon, sdata in sheet_items.items():
            db_item = by_key.get(_norm_text(canon))
            if not db_item:
                missing_in_db.append(sdata)
                continue
            if get_item_lock_mode(db_item) == "unlocked":
                skipped_unlocked.append(db_item["name"])
                continue

            old_pix = round(float(db_item.get("price_outlet") or 0), 2)
            old_p12 = round(float(db_item.get("installment_12") or 0), 2)
            old_p18 = round(float(db_item.get("installment_18") or 0), 2)

            new_pix = sdata["pix"]
            new_p12 = sdata["installment_12"]
            new_p18 = sdata["installment_18"]

            if old_pix == new_pix and old_p12 == new_p12 and old_p18 == new_p18:
                unchanged.append(db_item["name"])
                continue

            inst_text = ""
            if new_p12 > 0:
                inst_text = f"12x de R$ {new_p12:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")

            sql = """
                UPDATE outlet_items
                SET price_outlet = ?, installment_12 = ?, installment_18 = ?,
                    installments_text = ?, updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
            """
            if is_pg:
                sql = sql.replace("?", "%s")
            conn.execute(sql, (new_pix, new_p12, new_p18, inst_text, db_item["id"]))
            try:
                from services.price_history_service import record_price_change
                orig_val = float(db_item.get("price_original") or 0)
                record_price_change(
                    channel="outlet",
                    item_id=int(db_item["id"]),
                    model_name=db_item["name"],
                    new_prices={
                        "price_outlet": new_pix,
                        "price_original": orig_val,
                        "installment_12": new_p12,
                        "installment_18": new_p18,
                    },
                    old_prices={
                        "price_outlet": old_pix,
                        "price_original": orig_val,
                        "installment_12": old_p12,
                        "installment_18": old_p18,
                    },
                    source="sheet_sync",
                    changed_by="Sync Planilha",
                    conn=conn,
                )
            except Exception:
                pass
            updated.append({
                "model": db_item["name"],
                "old_price": old_pix,
                "new_price": new_pix,
                "old_p12": old_p12,
                "new_p12": new_p12,
                "old_p18": old_p18,
                "new_p18": new_p18,
            })
        conn.commit()

    now_str = datetime.now().strftime("%d/%m/%Y %H:%M:%S")
    set_outlet_setting("outlet_sheet_last_sync_at", now_str)
    set_outlet_setting(
        "outlet_sheet_last_sync_summary",
        f"{len(updated)} atualizado(s), {len(unchanged)} sem alteração, {len(missing_in_db)} ausente(s) no Outlet",
    )

    return {
        "updated_count": len(updated),
        "updated": updated,
        "unchanged_count": len(unchanged),
        "skipped_unlocked": skipped_unlocked,
        "missing_in_db": missing_in_db,
        "synced_at": now_str,
    }


def audit_channels_vs_pricing_sheet() -> Dict[str, Any]:
    """
    Compara os preços atuais de outlet_items e atacado_items no Supabase
    com as abas Varejopromoção e Atacado da planilha oficial.
    """
    wb = fetch_pricing_workbook()
    varejo_sheet = parse_varejo_promocao_sheet(wb)
    atacado_sheet = parse_atacado_sheet(wb)

    outlet_diffs: List[Dict[str, Any]] = []
    atacado_diffs: List[Dict[str, Any]] = []

    with db() as conn:
        o_rows = [dict(r) for r in conn.execute("SELECT id, name, slug, price_outlet, installment_12, installment_18, specs_json, status FROM outlet_items ORDER BY name").fetchall()]
        a_rows = [dict(r) for r in conn.execute("SELECT id, name, slug, price_outlet, price_atacado_plus, installment_12, installment_18, status FROM atacado_items ORDER BY name").fetchall()]

    o_by_key: Dict[str, Dict[str, Any]] = {}
    for r in o_rows:
        o_by_key[_norm_text(r["name"])] = r
        o_by_key[_norm_text(normalize_outlet_model_name(r["name"]))] = r

    matched_outlet_ids = set()
    for canon, sdata in varejo_sheet.items():
        db_item = o_by_key.get(_norm_text(canon))
        if not db_item:
            outlet_diffs.append({
                "model": sdata["raw_model"],
                "canonical": canon,
                "status": "missing_in_db",
                "db_price": None,
                "sheet_price": sdata["pix"],
                "db_p12": None,
                "sheet_p12": sdata["installment_12"],
                "db_p18": None,
                "sheet_p18": sdata["installment_18"],
                "db_status": "não cadastrado",
            })
            continue
        matched_outlet_ids.add(db_item["id"])
        db_pix = round(float(db_item.get("price_outlet") or 0), 2)
        db_p12 = round(float(db_item.get("installment_12") or 0), 2)
        db_p18 = round(float(db_item.get("installment_18") or 0), 2)
        is_diff = (db_pix != sdata["pix"]) or (db_p12 != sdata["installment_12"]) or (db_p18 != sdata["installment_18"])
        raw_specs = db_item.get("specs_json")
        has_multi_prices = False
        if raw_specs:
            try:
                import json as _json
                sp = _json.loads(raw_specs) if isinstance(raw_specs, str) else raw_specs
                has_multi_prices = bool(isinstance(sp, dict) and sp.get("color_prices"))
            except Exception:
                has_multi_prices = False
        outlet_diffs.append({
            "model": db_item["name"],
            "canonical": canon,
            "status": "price_diff" if is_diff else "ok",
            "db_price": db_pix,
            "sheet_price": sdata["pix"],
            "db_p12": db_p12,
            "sheet_p12": sdata["installment_12"],
            "db_p18": db_p18,
            "sheet_p18": sdata["installment_18"],
            "db_status": db_item.get("status"),
            "has_multi_prices": has_multi_prices,
        })

    for r in o_rows:
        if r["id"] not in matched_outlet_ids:
            outlet_diffs.append({
                "model": r["name"],
                "canonical": r["name"],
                "status": "not_in_sheet",
                "db_price": round(float(r.get("price_outlet") or 0), 2),
                "sheet_price": None,
                "db_p12": round(float(r.get("installment_12") or 0), 2),
                "sheet_p12": None,
                "db_p18": round(float(r.get("installment_18") or 0), 2),
                "sheet_p18": None,
                "db_status": r.get("status"),
            })

    from services.atacado_service import normalize_model_name as _norm_atacado_model

    a_by_key: Dict[str, Dict[str, Any]] = {}
    for r in a_rows:
        a_by_key[_norm_text(r["name"])] = r
        a_by_key[_norm_text((r.get("slug") or "").replace("-", " "))] = r
        a_by_key[_norm_text(_norm_atacado_model(r["name"]))] = r
    for model, sdata in atacado_sheet.items():
        db_item = a_by_key.get(_norm_text(model))
        if not db_item:
            atacado_diffs.append({
                "model": model,
                "status": "missing_in_db",
                "db_price": None,
                "sheet_price": sdata["atacado"],
                "db_plus": None,
                "sheet_plus": sdata["atacado_plus"],
                "db_status": "não cadastrado",
            })
            continue
        db_price = round(float(db_item.get("price_outlet") or 0), 2)
        db_plus = round(float(db_item.get("price_atacado_plus") or 0), 2)
        is_diff = (db_price != sdata["atacado"]) or (db_plus != sdata["atacado_plus"])
        atacado_diffs.append({
            "model": db_item["name"],
            "status": "price_diff" if is_diff else "ok",
            "db_price": db_price,
            "sheet_price": sdata["atacado"],
            "db_plus": db_plus,
            "sheet_plus": sdata["atacado_plus"],
            "db_status": db_item.get("status"),
        })

    return {
        "audited_at": datetime.now().strftime("%d/%m/%Y %H:%M:%S"),
        "sheet_url": f"https://docs.google.com/spreadsheets/d/{PRICES_SHEET_ID}/edit",
        "outlet": {
            "items": outlet_diffs,
            "diff_count": sum(1 for x in outlet_diffs if x["status"] == "price_diff"),
            "missing_count": sum(1 for x in outlet_diffs if x["status"] == "missing_in_db"),
            "ok_count": sum(1 for x in outlet_diffs if x["status"] == "ok"),
        },
        "atacado": {
            "items": atacado_diffs,
            "diff_count": sum(1 for x in atacado_diffs if x["status"] == "price_diff"),
            "missing_count": sum(1 for x in atacado_diffs if x["status"] == "missing_in_db"),
            "ok_count": sum(1 for x in atacado_diffs if x["status"] == "ok"),
        },
    }


def lookup_channel_price_hints_from_sheet(slug: str, name: str, channel: str = "outlet") -> Dict[str, Any]:
    """Consulta preços de um modelo na Planilha de Preços oficial para pré-preencher o modal."""
    import re
    compact = lambda v: re.sub(r"[^a-z0-9]", "", str(v or "").lower())
    target_compact = compact(name) or compact(slug)
    result: Dict[str, Any] = {"sheet_found": False, "sheet_model": "", "sheet_error": False}
    try:
        from services.atacado_service import normalize_model_name

        wb = fetch_pricing_workbook()
        if channel == "outlet":
            sheet_items = parse_varejo_promocao_sheet(wb)
            canon = normalize_outlet_model_name(name)
            match = sheet_items.get(canon)
            if not match:
                for k, v in sheet_items.items():
                    if compact(k) == target_compact or compact(v.get("raw_model")) == target_compact:
                        match = v
                        break
            if match:
                result.update({
                    "sheet_found": True,
                    "sheet_model": str(match.get("raw_model") or canon),
                    "price_original": float(match.get("base_cartao") or match.get("pix") or 0),
                    "price_outlet": float(match.get("pix") or 0),
                    "installment_12": float(match.get("installment_12") or 0),
                    "installment_18": float(match.get("installment_18") or 0),
                })
        elif channel == "atacado":
            sheet_items = parse_atacado_sheet(wb)
            canon = normalize_model_name(name)
            match = sheet_items.get(canon)
            if not match:
                for k, v in sheet_items.items():
                    if compact(k) == target_compact or compact(v.get("raw_model")) == target_compact:
                        match = v
                        break
            if match:
                result.update({
                    "sheet_found": True,
                    "sheet_model": str(match.get("raw_model") or canon),
                    "price_original": float(match.get("sugerido_varejo") or match.get("atacado") or 0),
                    "price_outlet": float(match.get("atacado") or 0),
                    "installment_12": float(match.get("varejo_12x_parc") or 0),
                    "installment_18": float(match.get("varejo_18x_parc") or 0),
                })
    except Exception as ex:
        logger.warning("Falha ao consultar Planilha de Preços para %s (%s): %s", name, channel, ex)
        result["sheet_error"] = True
    return result

"""
M-One Product Price History Service (services/price_history_service.py)
Arquitetura unificada de histórico de preços por produto para Atacado e Varejo (Outlet).
- Registra alterações reais (> R$ 0,01) evitando ruído em edições sem mudança de valor.
- REGRA INEGOCIÁVEL: Só grava histórico após o preço ser efetivamente salvo/sincronizado
  nas tabelas dos canais (atacado_items / outlet_items). Alterações apenas na planilha
  que não foram sincronizadas para o ar NUNCA devem ser registradas.
- Suporta carga retroativa de snapshots e consulta com métricas resumo para gráfico de linhas.
Segregação modular anti-monólito (< 500 linhas).
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from database import db

logger = logging.getLogger(__name__)

_SCHEMA_READY = False


def _is_pg(conn) -> bool:
    return hasattr(conn, "conn") or type(conn).__name__ == "PGConnWrapper"


def _run_exec(conn, query: str, params: tuple = ()):
    if _is_pg(conn):
        query = query.replace("?", "%s")
    return conn.execute(query, params)


def ensure_price_history_schema() -> None:
    """Garante a existência da tabela unificada product_price_history no banco."""
    global _SCHEMA_READY
    if _SCHEMA_READY:
        return
    with db() as conn:
        if _is_pg(conn):
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS product_price_history (
                    id SERIAL PRIMARY KEY,
                    channel TEXT NOT NULL,
                    item_id INTEGER NOT NULL,
                    model_name TEXT NOT NULL,
                    price_outlet NUMERIC(12, 2) DEFAULT 0,
                    price_original NUMERIC(12, 2) DEFAULT 0,
                    installment_12 NUMERIC(12, 2) DEFAULT 0,
                    installment_18 NUMERIC(12, 2) DEFAULT 0,
                    previous_price_outlet NUMERIC(12, 2),
                    delta_amount NUMERIC(12, 2) DEFAULT 0,
                    delta_percent NUMERIC(8, 2) DEFAULT 0,
                    source TEXT NOT NULL DEFAULT 'manual_edit',
                    changed_by TEXT NOT NULL DEFAULT 'Sistema',
                    notes TEXT DEFAULT '',
                    created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
                );
                """
            )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_pph_channel_item_date
                ON product_price_history (channel, item_id, created_at ASC);
                """
            )
        else:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS product_price_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    channel TEXT NOT NULL,
                    item_id INTEGER NOT NULL,
                    model_name TEXT NOT NULL,
                    price_outlet REAL DEFAULT 0,
                    price_original REAL DEFAULT 0,
                    installment_12 REAL DEFAULT 0,
                    installment_18 REAL DEFAULT 0,
                    previous_price_outlet REAL,
                    delta_amount REAL DEFAULT 0,
                    delta_percent REAL DEFAULT 0,
                    source TEXT NOT NULL DEFAULT 'manual_edit',
                    changed_by TEXT NOT NULL DEFAULT 'Sistema',
                    notes TEXT DEFAULT '',
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
                """
            )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_pph_channel_item_date
                ON product_price_history (channel, item_id, created_at ASC);
                """
            )
        conn.commit()
    _SCHEMA_READY = True


def _to_float(val: Any) -> float:
    try:
        return round(float(val or 0), 2)
    except (TypeError, ValueError):
        return 0.0


def record_price_change(
    channel: str,
    item_id: int,
    model_name: str,
    new_prices: Dict[str, Any],
    old_prices: Optional[Dict[str, Any]] = None,
    source: str = "manual_edit",
    changed_by: str = "Sistema",
    notes: str = "",
    created_at: Optional[str] = None,
    conn=None,
) -> bool:
    """
    Grava um evento de alteração de preço somente se houver variação > R$ 0,01
    em relação ao último registro (ou old_prices) ou se for o primeiro registro do item.
    """
    ensure_price_history_schema()

    new_out = _to_float(new_prices.get("price_outlet"))
    new_orig = _to_float(new_prices.get("price_original"))
    new_i12 = _to_float(new_prices.get("installment_12"))
    new_i18 = _to_float(new_prices.get("installment_18"))

    if new_out <= 0 and new_orig <= 0:
        return False

    def _execute(c) -> bool:
        latest = _run_exec(
            c,
            """
            SELECT price_outlet, price_original, installment_12, installment_18
            FROM product_price_history
            WHERE channel = ? AND item_id = ?
            ORDER BY created_at DESC, id DESC
            LIMIT 1
            """,
            (channel, item_id),
        ).fetchone()

        ref = dict(latest) if latest else (old_prices if old_prices else None)

        if ref is not None:
            prev_out = _to_float(ref.get("price_outlet"))
            prev_orig = _to_float(ref.get("price_original"))
            prev_i12 = _to_float(ref.get("installment_12"))
            prev_i18 = _to_float(ref.get("installment_18"))

            changed = (
                abs(new_out - prev_out) > 0.01
                or abs(new_orig - prev_orig) > 0.01
                or abs(new_i12 - prev_i12) > 0.01
                or abs(new_i18 - prev_i18) > 0.01
            )
            if latest and not changed:
                return False
        else:
            prev_out = None

        delta_amt = round(new_out - prev_out, 2) if prev_out is not None else 0.0
        delta_pct = round((delta_amt / prev_out) * 100, 2) if prev_out and prev_out > 0 else 0.0

        if created_at:
            _run_exec(
                c,
                """
                INSERT INTO product_price_history (
                    channel, item_id, model_name,
                    price_outlet, price_original, installment_12, installment_18,
                    previous_price_outlet, delta_amount, delta_percent,
                    source, changed_by, notes, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    channel,
                    item_id,
                    model_name,
                    new_out,
                    new_orig,
                    new_i12,
                    new_i18,
                    prev_out,
                    delta_amt,
                    delta_pct,
                    source,
                    changed_by or "Sistema",
                    notes,
                    created_at,
                ),
            )
        else:
            _run_exec(
                c,
                """
                INSERT INTO product_price_history (
                    channel, item_id, model_name,
                    price_outlet, price_original, installment_12, installment_18,
                    previous_price_outlet, delta_amount, delta_percent,
                    source, changed_by, notes
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    channel,
                    item_id,
                    model_name,
                    new_out,
                    new_orig,
                    new_i12,
                    new_i18,
                    prev_out,
                    delta_amt,
                    delta_pct,
                    source,
                    changed_by or "Sistema",
                    notes,
                ),
            )
        return True

    if conn is not None:
        return _execute(conn)

    with db() as own_conn:
        inserted = _execute(own_conn)
        own_conn.commit()
        return inserted


def _norm_model_key(name: str) -> str:
    cleaned = (name or "").upper().replace("MAJ", "").strip()
    return "".join(ch for ch in cleaned if ch.isalnum())


def _find_cross_channel_series(conn, channel: str, model_name: str, since_dt: Optional[datetime]) -> Dict[str, Any]:
    """Busca a série histórica do mesmo modelo no canal oposto (outlet <-> atacado)."""
    other_channel = "atacado" if channel == "outlet" else "outlet"
    other_table = "atacado_items" if other_channel == "atacado" else "outlet_items"
    target_key = _norm_model_key(model_name)
    if not target_key:
        return {"channel": other_channel, "series": []}

    candidates = _run_exec(conn, f"SELECT id, name, slug FROM {other_table}").fetchall()
    matched_id = None
    for c in candidates:
        cd = dict(c)
        if _norm_model_key(cd.get("name") or "") == target_key or _norm_model_key(cd.get("slug") or "") == target_key:
            matched_id = int(cd["id"])
            break

    if not matched_id:
        return {"channel": other_channel, "series": []}

    if since_dt is not None:
        rows = _run_exec(
            conn,
            """
            SELECT price_outlet, created_at
            FROM product_price_history
            WHERE channel = ? AND item_id = ? AND created_at >= ?
            ORDER BY created_at ASC, id ASC
            """,
            (other_channel, matched_id, since_dt.isoformat()),
        ).fetchall()
    else:
        rows = _run_exec(
            conn,
            """
            SELECT price_outlet, created_at
            FROM product_price_history
            WHERE channel = ? AND item_id = ?
            ORDER BY created_at ASC, id ASC
            """,
            (other_channel, matched_id),
        ).fetchall()

    series = []
    for r in rows:
        rd = dict(r)
        cr = rd.get("created_at")
        series.append({
            "price_outlet": _to_float(rd.get("price_outlet")),
            "created_at": cr.isoformat() if hasattr(cr, "isoformat") else str(cr or ""),
        })
    return {"channel": other_channel, "item_id": matched_id, "series": series}


def get_item_price_history(channel: str, item_id: int, period: str = "all") -> Dict[str, Any]:
    """Retorna a série histórica e métricas resumo de um produto para o gráfico de linhas."""
    ensure_price_history_schema()

    since_dt: Optional[datetime] = None
    now_utc = datetime.now(timezone.utc)
    if period == "30d":
        since_dt = now_utc - timedelta(days=30)
    elif period == "90d":
        since_dt = now_utc - timedelta(days=90)
    elif period == "1y":
        since_dt = now_utc - timedelta(days=365)

    with db() as conn:
        if since_dt is not None:
            rows = _run_exec(
                conn,
                """
                SELECT id, channel, item_id, model_name,
                       price_outlet, price_original, installment_12, installment_18,
                       previous_price_outlet, delta_amount, delta_percent,
                       source, changed_by, notes, created_at
                FROM product_price_history
                WHERE channel = ? AND item_id = ? AND created_at >= ?
                ORDER BY created_at ASC, id ASC
                """,
                (channel, item_id, since_dt.isoformat()),
            ).fetchall()
        else:
            rows = _run_exec(
                conn,
                """
                SELECT id, channel, item_id, model_name,
                       price_outlet, price_original, installment_12, installment_18,
                       previous_price_outlet, delta_amount, delta_percent,
                       source, changed_by, notes, created_at
                FROM product_price_history
                WHERE channel = ? AND item_id = ?
                ORDER BY created_at ASC, id ASC
                """,
                (channel, item_id),
            ).fetchall()

    events: List[Dict[str, Any]] = []
    for r in rows:
        d = dict(r)
        created_raw = d.get("created_at")
        if hasattr(created_raw, "isoformat"):
            created_iso = created_raw.isoformat()
        else:
            created_iso = str(created_raw or "")
        events.append(
            {
                "id": d["id"],
                "channel": d["channel"],
                "item_id": d["item_id"],
                "model_name": d["model_name"],
                "price_outlet": _to_float(d.get("price_outlet")),
                "price_original": _to_float(d.get("price_original")),
                "installment_12": _to_float(d.get("installment_12")),
                "installment_18": _to_float(d.get("installment_18")),
                "previous_price_outlet": _to_float(d["previous_price_outlet"]) if d.get("previous_price_outlet") is not None else None,
                "delta_amount": _to_float(d.get("delta_amount")),
                "delta_percent": _to_float(d.get("delta_percent")),
                "source": d.get("source") or "manual_edit",
                "changed_by": d.get("changed_by") or "Sistema",
                "notes": d.get("notes") or "",
                "created_at": created_iso,
            }
        )

    prices = [e["price_outlet"] for e in events if e["price_outlet"] > 0]
    if prices:
        first_p = prices[0]
        current_p = prices[-1]
        min_p = min(prices)
        max_p = max(prices)
        var_amt = round(current_p - first_p, 2)
        var_pct = round((var_amt / first_p) * 100, 2) if first_p > 0 else 0.0
    else:
        first_p = current_p = min_p = max_p = var_amt = var_pct = 0.0

    model_name = events[-1]["model_name"] if events else ""
    if not model_name:
        tbl = "atacado_items" if channel == "atacado" else "outlet_items"
        with db() as conn:
            row = _run_exec(conn, f"SELECT name FROM {tbl} WHERE id = ?", (item_id,)).fetchone()
            if row:
                model_name = dict(row).get("name") or ""

    with db() as conn:
        cross_channel = _find_cross_channel_series(conn, channel, model_name, since_dt)

    return {
        "channel": channel,
        "item_id": item_id,
        "period": period,
        "summary": {
            "current_price": current_p,
            "first_price": first_p,
            "min_price": min_p,
            "max_price": max_p,
            "variation_amount": var_amt,
            "variation_percent": var_pct,
            "total_events": len(events),
        },
        "events": events,
        "cross_channel": cross_channel,
    }


# ---------------------------------------------------------------------------
# Carga Histórica Oficial do Atacado (3 Snapshots Fornecidos)
# ---------------------------------------------------------------------------
_ATACADO_HISTORICAL_TIMELINE = [
    # (modelo_chave, base_atacado, varejo_ref, alt1_21_12, alt2_23_12, regra_alt2)
    ("CLASSIC 1000", 5490.00, 9376.00, 6039.00, 5682.15, "+3,5% s/ base"),
    ("DB-ZERO", 6990.00, 10256.00, 7689.00, 7234.65, "+3,5% s/ base"),
    ("FLOW ONE", 5999.00, 8990.00, 6598.90, 6208.97, "+3,5% s/ base"),
    ("GP1000", 8490.00, 12470.58, 9339.00, 8787.15, "+3,5% s/ base"),
    ("M2", 7590.00, 10256.00, 8349.00, 7855.65, "+3,5% s/ base"),
    ("M50 PRO", 5990.00, 7997.00, 6589.00, 6469.20, "+8% s/ base (Bike)"),
    ("M9 PRO", 5790.00, 6497.00, 6369.00, 6253.20, "+8% s/ base (Bike)"),
    ("MAX 12", 6590.00, 8990.00, 7249.00, 6820.65, "+3,5% s/ base"),
    ("NOVA", 6390.00, 10990.00, 7029.00, 6613.65, "+3,5% s/ base"),
    ("RIDE ON", 5000.00, 6990.00, 5500.00, 5175.00, "+3,5% s/ base"),
    ("RZ-110", 6721.80, 9669.51, 7393.98, 6957.06, "+3,5% s/ base"),
    ("Sport 701 short", 8036.58, 11490.00, 8840.24, 8317.86, "+3,5% s/ base"),
    ("V8 MINI ULTRA", 4600.00, 6490.00, 5060.00, 4968.00, "+8% s/ base (Bike)"),
    ("V80 PRO", 5500.00, 6497.00, 6050.00, 5940.00, "+8% s/ base (Bike)"),
    ("VITTORIA", 7590.00, 10990.00, 8349.00, 7855.65, "+3,5% s/ base"),
    ("V20 ULTRA", 5400.00, 7197.00, 5940.00, 5832.00, "+8% s/ base (Bike)"),
    ("X15 PRO", 6490.00, 10990.00, 7139.00, 6717.15, "+3,5% s/ base"),
    ("Mantis", 7490.00, 9990.00, 8239.00, 8089.20, "+8% s/ base (Bike)"),
    ("JM125", 12000.00, 19990.00, 13200.00, 12420.00, "+3,5% s/ base"),
]


def _norm_model_key(name: str) -> str:
    return "".join(ch for ch in (name or "").upper() if ch.isalnum())


def seed_atacado_historical_timeline() -> Dict[str, int]:
    """
    Popula de forma idempotente os 3 snapshots históricos do Atacado para os 19 modelos
    e cria snapshot inicial para eventuais modelos adicionais sem histórico.
    """
    ensure_price_history_schema()
    timeline_map = {_norm_model_key(row[0]): row for row in _ATACADO_HISTORICAL_TIMELINE}
    # Aliases conhecidos no banco (ex: MAX 12 MAJ -> MAX 12)
    timeline_map[_norm_model_key("MAX 12 MAJ")] = timeline_map[_norm_model_key("MAX 12")]

    seeded_items = 0
    inserted_events = 0

    with db() as conn:
        items = _run_exec(
            conn,
            "SELECT id, name, slug, price_outlet, price_original, installment_12, installment_18 FROM atacado_items ORDER BY id",
        ).fetchall()

        for raw in items:
            item = dict(raw)
            item_id = int(item["id"])
            existing_count = _run_exec(
                conn,
                "SELECT COUNT(*) AS c FROM product_price_history WHERE channel = 'atacado' AND item_id = ?",
                (item_id,),
            ).fetchone()
            if existing_count and int(dict(existing_count)["c"]) > 0:
                continue

            key = _norm_model_key(item.get("name") or "")
            slug_key = _norm_model_key(item.get("slug") or "")
            hist = timeline_map.get(key) or timeline_map.get(slug_key)

            if hist:
                _, base_atk, ref_var, alt1_atk, alt2_atk, regra_alt2 = hist
                db_orig = _to_float(item.get("price_original")) or ref_var
                db_i12 = _to_float(item.get("installment_12"))
                db_i18 = _to_float(item.get("installment_18"))

                # Snapshot 1: Base Original (anterior a 21/12/2026)
                if record_price_change(
                    channel="atacado",
                    item_id=item_id,
                    model_name=item["name"],
                    new_prices={"price_outlet": base_atk, "price_original": ref_var, "installment_12": 0, "installment_18": 0},
                    source="initial_snapshot",
                    changed_by="Base Original",
                    notes="Base Original (anterior a 21/12/2026)",
                    created_at="2026-12-20T12:00:00-03:00",
                    conn=conn,
                ):
                    inserted_events += 1

                # Snapshot 2: Alteração #1 — 2026-12-21 (+10% linear)
                if record_price_change(
                    channel="atacado",
                    item_id=item_id,
                    model_name=item["name"],
                    new_prices={"price_outlet": alt1_atk, "price_original": ref_var, "installment_12": 0, "installment_18": 0},
                    source="historical_import",
                    changed_by="Tabela Atacado",
                    notes="Alteração #1: Aumento linear +10% sobre a base original",
                    created_at="2026-12-21T10:00:00-03:00",
                    conn=conn,
                ):
                    inserted_events += 1

                # Snapshot 3: Alteração #2 — 2026-12-23 (Vigente atual)
                if record_price_change(
                    channel="atacado",
                    item_id=item_id,
                    model_name=item["name"],
                    new_prices={"price_outlet": alt2_atk, "price_original": db_orig, "installment_12": db_i12, "installment_18": db_i18},
                    source="historical_import",
                    changed_by="Tabela Atacado",
                    notes=f"Alteração #2 ({regra_alt2}) — Preço Vigente Atual",
                    created_at="2026-12-23T09:00:00-03:00",
                    conn=conn,
                ):
                    inserted_events += 1
                seeded_items += 1
            else:
                if record_price_change(
                    channel="atacado",
                    item_id=item_id,
                    model_name=item["name"],
                    new_prices={
                        "price_outlet": _to_float(item.get("price_outlet")),
                        "price_original": _to_float(item.get("price_original")),
                        "installment_12": _to_float(item.get("installment_12")),
                        "installment_18": _to_float(item.get("installment_18")),
                    },
                    source="initial_snapshot",
                    changed_by="Marco Zero",
                    notes="Snapshot inicial do preço vigente no M-One",
                    created_at="2026-12-23T09:00:00-03:00",
                    conn=conn,
                ):
                    inserted_events += 1
                    seeded_items += 1

        conn.commit()

    return {"seeded_items": seeded_items, "inserted_events": inserted_events}


def seed_outlet_initial_snapshots() -> Dict[str, int]:
    """Cria de forma idempotente o snapshot inicial (marco zero) para todos os itens do Varejo/Outlet."""
    ensure_price_history_schema()
    seeded_items = 0
    inserted_events = 0

    with db() as conn:
        items = _run_exec(
            conn,
            "SELECT id, name, price_outlet, price_original, installment_12, installment_18 FROM outlet_items ORDER BY id",
        ).fetchall()

        for raw in items:
            item = dict(raw)
            item_id = int(item["id"])
            existing_count = _run_exec(
                conn,
                "SELECT COUNT(*) AS c FROM product_price_history WHERE channel = 'outlet' AND item_id = ?",
                (item_id,),
            ).fetchone()
            if existing_count and int(dict(existing_count)["c"]) > 0:
                continue

            if record_price_change(
                channel="outlet",
                item_id=item_id,
                model_name=item["name"],
                new_prices={
                    "price_outlet": _to_float(item.get("price_outlet")),
                    "price_original": _to_float(item.get("price_original")),
                    "installment_12": _to_float(item.get("installment_12")),
                    "installment_18": _to_float(item.get("installment_18")),
                },
                source="initial_snapshot",
                changed_by="Marco Zero",
                notes="Snapshot inicial do preço vigente no Outlet / Varejo",
                conn=conn,
            ):
                inserted_events += 1
                seeded_items += 1

        conn.commit()

    return {"seeded_items": seeded_items, "inserted_events": inserted_events}

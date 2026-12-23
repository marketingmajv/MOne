"""
M-One Product Price History Routes (routes/price_history_routes.py)
Endpoints JSON para consulta do histórico de preços (Atacado e Varejo/Outlet).
Protegido pela feature flag Beta Restrito: product_price_history.
"""

from __future__ import annotations

from flask import Blueprint, jsonify, request

from routes.helpers import current_user, login_required, user_has_permission
from services.price_history_service import get_item_price_history

price_history_bp = Blueprint("price_history", __name__)

_ALLOWED_CHANNELS = {"atacado", "outlet"}
_ALLOWED_PERIODS = {"30d", "90d", "1y", "all"}


@price_history_bp.route("/api/price-history/<channel>/<int:item_id>", methods=["GET"])
@login_required
def api_get_price_history(channel: str, item_id: int):
    """Retorna a linha do tempo de alterações de preço e métricas resumo do produto."""
    me = current_user()
    if not (user_has_permission(me, "product_price_history") or user_has_permission(me, "sales_price_hub")):
        return jsonify({"success": False, "error": "Recurso em Beta Restrito. Acesso não autorizado."}), 403

    ch = (channel or "").strip().lower()
    if ch not in _ALLOWED_CHANNELS:
        return jsonify({"success": False, "error": "Canal inválido. Use 'atacado' ou 'outlet'."}), 400

    period = (request.args.get("period") or "all").strip().lower()
    if period not in _ALLOWED_PERIODS:
        period = "all"

    data = get_item_price_history(ch, item_id, period=period)
    return jsonify({"success": True, **data}), 200

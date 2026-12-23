"""
M-One Sales Price Hub Routes (routes/sales_price_hub_routes.py)
Página somente-leitura para vendedores consultarem preços, tendências e histórico
dos canais Atacado e Varejo (Outlet).
Protegido pela feature flag Beta Restrito: sales_price_hub.
"""

from __future__ import annotations

from flask import Blueprint, flash, redirect, render_template, url_for

from routes.helpers import current_user, login_required, user_has_permission
from services.sales_price_hub_service import get_sales_price_hub_data

sales_price_hub_bp = Blueprint("sales_price_hub", __name__)


@sales_price_hub_bp.route("/consulta-precos", methods=["GET"])
@login_required
def index():
    """Painel de Consulta Comercial para Vendedores (Atacado & Varejo)."""
    me = current_user()
    if not user_has_permission(me, "sales_price_hub"):
        flash("Recurso em Beta Restrito. Solicite liberação à diretoria.", "warning")
        return redirect(url_for("dashboard"))

    data = get_sales_price_hub_data()
    is_super_admin = ((me or {}).get("username") or "").strip().lower() in ("jam", "fauzer")
    return render_template(
        "sales_price_hub.html",
        hub_data=data,
        is_super_admin=is_super_admin,
    )

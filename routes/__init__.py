"""
M-One Routes Package (Flask Blueprints)
Centraliza o registro de todos os módulos de rotas e garante retrocompatibilidade total.
"""

from routes.auth_routes import auth_bp
from routes.dashboard_routes import dashboard_bp
from routes.sales_routes import sales_bp
from routes.stock_routes import stock_bp
from routes.stock_audit_routes import stock_audit_bp
from routes.stock_chassis_sales_routes import stock_chassis_sales_bp
from routes.freight_routes import freight_bp
from routes.finance_routes import finance_bp
from routes.webhook_routes import webhook_bp
from routes.product_routes import product_bp
from routes.import_routes import import_bp
from routes.import_financial_routes import import_financial_bp
from routes.import_document_routes import import_document_bp
from routes.import_rules_routes import import_rules_bp
from routes.bling_routes import bling_bp
from routes.copilot_routes import copilot_bp
from routes.user_routes import user_bp
from routes.infra_routes import infra_bp
from routes.connections_routes import connections_bp
from routes.backup_routes import backup_bp
from routes.import_settlement_routes import import_settlement_bp
from routes.import_repository_routes import import_repository_bp
from routes.mpay_routes import mpay_bp
from routes.import_lifecycle_routes import import_lifecycle_bp
from routes.document_center_routes import document_center_bp
from routes.data_sources_routes import data_sources_bp
from routes.outlet_routes import outlet_bp
from routes.atacado_routes import atacado_bp
from routes.price_history_routes import price_history_bp
from routes.sales_price_hub_routes import sales_price_hub_bp
from routes.pricing_sync_routes import pricing_sync_bp
from routes.fiscal_pricing_routes import fiscal_pricing_bp
from routes.freight_data_source_routes import freight_data_source_bp
from routes.showroom_routes import showroom_bp
from routes.implementation_plan_routes import implementation_plan_bp
from routes.botconversa_routes import botconversa_bp
from routes.custom_catalog_routes import custom_catalog_bp
from routes.prospector_routes import prospector_bp
from routes.radar_routes import radar_bp
from routes.maintenance_routes import maintenance_bp
from routes.employee_portal_routes import employee_portal_bp
from routes.employee_alignment_routes import employee_alignment_bp
from routes.employee_quality_report_routes import employee_quality_report_bp
from routes.support_routes import support_bp
from routes.product_hub_routes import product_hub_bp
from routes.internal_analysis_routes import internal_analysis_bp
from routes.workshop_schedule_routes import workshop_schedule_bp
from routes.lgpd_offboarding_routes import lgpd_offboarding_bp
from routes.workshop_photo_routes import workshop_photo_bp
from routes.cycle_pages_routes import cycle_pages_bp
from routes.seo_routes import seo_bp

ALL_BLUEPRINTS = [
    auth_bp,
    dashboard_bp,
    product_hub_bp,
    internal_analysis_bp,
    cycle_pages_bp,
    support_bp,
    employee_portal_bp,
    employee_alignment_bp,
    employee_quality_report_bp,
    sales_bp,
    stock_bp,
    stock_audit_bp,
    stock_chassis_sales_bp,
    freight_bp,
    freight_data_source_bp,
    finance_bp,
    webhook_bp,
    product_bp,
    import_bp,
    import_lifecycle_bp,
    import_financial_bp,
    import_document_bp,
    import_rules_bp,
    import_settlement_bp,
    import_repository_bp,
    document_center_bp,
    data_sources_bp,
    fiscal_pricing_bp,
    bling_bp,
    copilot_bp,
    user_bp,
    infra_bp,
    connections_bp,
    backup_bp,
    mpay_bp,
    outlet_bp,
    atacado_bp,
    price_history_bp,
    sales_price_hub_bp,
    pricing_sync_bp,
    showroom_bp,
    implementation_plan_bp,
    botconversa_bp,
    custom_catalog_bp,
    prospector_bp,
    radar_bp,
    maintenance_bp,
    seo_bp,
    workshop_schedule_bp,
    lgpd_offboarding_bp,
    workshop_photo_bp,
]


def register_blueprints(app):
    """Registra todos os blueprints e cria aliases de endpoint para compatibilidade total com resiliência defensiva."""
    for bp in ALL_BLUEPRINTS:
        try:
            app.register_blueprint(bp)
        except Exception as e:
            import logging
            logging.getLogger(__name__).error("[CRITICAL] Falha ao registrar Blueprint %s: %s", getattr(bp, "name", bp), e, exc_info=True)

    # Injetar aliases curtos (ex: 'sales' -> 'sales.sales') para compatibilidade de url_for nos templates legados
    for rule in list(app.url_map.iter_rules()):
        try:
            if "." in rule.endpoint:
                short_name = rule.endpoint.split(".", 1)[1]
                if short_name not in app.view_functions:
                    app.add_url_rule(
                        rule.rule,
                        endpoint=short_name,
                        view_func=app.view_functions[rule.endpoint],
                        methods=rule.methods,
                    )
        except Exception:
            pass

"""
M-One Outlet Blueprint (routes/outlet_routes.py)
Rotas do Catálogo Promocional Outlet MAJ Mobilidade e Painel Administrativo.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import re
from pathlib import Path
from flask import Blueprint, flash, jsonify, redirect, render_template, request, url_for
from werkzeug.utils import secure_filename

from routes.helpers import audit, login_required, roles_required
from services.outlet_service import (
    delete_outlet_item,
    ensure_outlet_schema,
    get_all_outlet_items,
    get_all_outlet_settings,
    get_outlet_item_by_id_or_slug,
    get_outlet_setting,
    save_outlet_item,
    set_outlet_setting,
    slugify,
)
from services.product_hierarchy_guard import filter_channel_items, validate_channel_write
from services.campaign_thumb_service import enrich_items_with_effective_thumbs


logger = logging.getLogger(__name__)

outlet_bp = Blueprint("outlet", __name__)
BASE_DIR = Path(__file__).resolve().parent.parent

if os.environ.get("VERCEL"):
    UPLOAD_OUTLET_DIR = Path("/tmp/uploads/outlet")
else:
    UPLOAD_OUTLET_DIR = BASE_DIR / "static" / "img" / "outlet" / "uploads"

try:
    UPLOAD_OUTLET_DIR.mkdir(parents=True, exist_ok=True)
except Exception as e:
    logger.debug("Upload outlet dir mkdir warning: %s", e)


# -------------------------------------------------------------------------
# ROTAS PÚBLICAS DO CATÁLOGO OUTLET
# -------------------------------------------------------------------------

@outlet_bp.route("/outlet")
def catalog():
    """Landing Page Pública do Outlet MAJ Mobilidade."""
    ensure_outlet_schema()
    category = request.args.get("categoria", "").strip()
    search = request.args.get("busca", "").strip()

    items = enrich_items_with_effective_thumbs(
        filter_channel_items(
            "outlet",
            get_all_outlet_items(status="active", search=search if search else None, only_available=True),
        ),
        channel="outlet",
    )
    
    if category and category != "all":
        items = [i for i in items if category.lower() in (i.get("category") or "").lower()]

    # Totalizadores para badges
    total_vehicles = sum(int(i.get("stock_qty") or 0) for i in items)

    outlet_settings = get_all_outlet_settings()
    raw_wa = outlet_settings.get("whatsapp_number") or "5527996051538"
    whatsapp_number = re.sub(r"\D", "", str(raw_wa)) or "5527996051538"
    title = outlet_settings.get("outlet_title") or "OUTLET MAJ MOBILIDADE"
    whatsapp_message = outlet_settings.get(
        "whatsapp_message",
        "Olá! Gostei do {model} da promoção {campanha} por {price} e quero aproveitar a promoção. Ainda está disponível?"
    ).replace("{campanha}", title)
    whatsapp_floating_message = outlet_settings.get(
        "whatsapp_floating_message",
        "Olá! Estou navegando na promoção {campanha} e gostaria de tirar algumas dúvidas com um consultor."
    ).replace("{campanha}", title)
    subtitle = outlet_settings.get("outlet_subtitle") or "Queima de Estoque Oficial • Veículos Elétricos com Descontos Exclusivos"
    urgency_text = outlet_settings.get("outlet_urgency_text") or "ÚLTIMAS UNIDADES A PRONTA ENTREGA • PARCELAMENTO EM ATÉ 18X"

    # Extrair categorias únicas para filtros
    all_categories = sorted(list({i.get("category") for i in items if i.get("category")}))

    # 4 Cards de Destaque / Estatísticas do Hero
    hero_stats = {
        "card_1_number": f"{len(items)}+",
        "card_1_label": outlet_settings.get("stat_card_1_label") or "Modelos Disponíveis",
        "card_2_number": outlet_settings.get("stat_card_2_number") or "18X",
        "card_2_label": outlet_settings.get("stat_card_2_label") or "Parcelamento Facilitado",
        "card_3_number": outlet_settings.get("stat_card_3_number") or "Até 50%",
        "card_3_label": outlet_settings.get("stat_card_3_label") or "Abaixo da Tabela",
        "card_4_number": outlet_settings.get("stat_card_4_number") or "100%",
        "card_4_label": outlet_settings.get("stat_card_4_label") or "Revisados e com Garantia",
    }

    from routes.helpers import current_user
    from services.user_permission_service import user_has_permission_check
    me_pub = current_user()
    show_assembly_beta = bool(me_pub and user_has_permission_check(me_pub, "outlet_assembly_flag"))
    return render_template(
        "outlet/catalog.html", items=items, whatsapp_number=whatsapp_number,
        whatsapp_message=whatsapp_message, whatsapp_floating_message=whatsapp_floating_message,
        title=title, subtitle=subtitle, urgency_text=urgency_text, categories=all_categories,
        current_category=category, search_query=search, total_vehicles=total_vehicles,
        hero_stats=hero_stats, show_assembly_beta=show_assembly_beta,
    )


@outlet_bp.route("/outlet/<identifier>")
def product_detail(identifier):
    """Detalhes de um produto específico (retorna JSON para o modal ou página individual)."""
    item = get_outlet_item_by_id_or_slug(identifier)
    if not item:
        if request.headers.get("X-Requested-With") == "XMLHttpRequest" or request.args.get("format") == "json":
            return jsonify({"success": False, "error": "Produto não encontrado"}), 404
        flash("Produto não encontrado no Outlet.", "warning")
        return redirect(url_for("outlet.catalog"))
    item = enrich_items_with_effective_thumbs([item], channel="outlet")[0]

    if request.headers.get("X-Requested-With") == "XMLHttpRequest" or request.args.get("format") == "json":
        return jsonify({"success": True, "item": item})

    return redirect(url_for("outlet.catalog"))


# -------------------------------------------------------------------------
# ROTAS DO PAINEL ADMINISTRATIVO (M-ONE)
# -------------------------------------------------------------------------

@outlet_bp.route("/admin/outlet")
@login_required
@roles_required("admin", "support")
def admin_outlet():
    """Painel de Gestão do Outlet dentro do M-One."""
    ensure_outlet_schema()
    status_filter = request.args.get("status", "all")
    search = request.args.get("q", "").strip()

    items = enrich_items_with_effective_thumbs(
        get_all_outlet_items(status=status_filter if status_filter != "all" else None, search=search),
        channel="outlet"
    )
    # Diretriz 03: Apenas produtos habilitados para o Outlet na Central (não descontinuados e sync_outlet=True)
    items = filter_channel_items("outlet", items)

    # Estatísticas rápidas (Estoque ativo de pronta entrega)
    active_items = [i for i in items if i.get("status") == "active"] if status_filter == "all" else items
    total_qty = sum(int(i.get("stock_qty") or 0) for i in active_items)
    total_active = sum(1 for i in items if i.get("status") == "active")
    total_potential_revenue = sum(float(i.get("price_outlet") or 0) * int(i.get("stock_qty") or 0) for i in active_items)

    settings = {
        "whatsapp_number": get_outlet_setting("whatsapp_number", "5527999999999"),
        "whatsapp_message": get_outlet_setting("whatsapp_message", "Olá! Gostei do {model} da promoção {campanha} por {price} e quero aproveitar a promoção. Ainda está disponível?"),
        "whatsapp_floating_message": get_outlet_setting("whatsapp_floating_message", "Olá! Estou navegando na promoção {campanha} e gostaria de tirar algumas dúvidas com um consultor."),
        "outlet_title": get_outlet_setting("outlet_title", "OUTLET MAJ MOBILIDADE"),
        "outlet_subtitle": get_outlet_setting("outlet_subtitle", "Queima de Estoque Oficial • Mais de 440 Veículos Elétricos"),
        "outlet_urgency_text": get_outlet_setting("outlet_urgency_text", "ÚLTIMAS UNIDADES A PRONTA ENTREGA • PARCELAMENTO EM ATÉ 18X"),
        "outlet_last_sync_at": get_outlet_setting("outlet_last_sync_at", ""),
        "outlet_last_sync_summary": get_outlet_setting("outlet_last_sync_summary", ""),
        "stat_card_1_label": get_outlet_setting("stat_card_1_label", "Modelos Disponíveis"),
        "stat_card_2_number": get_outlet_setting("stat_card_2_number", "18X"),
        "stat_card_2_label": get_outlet_setting("stat_card_2_label", "Parcelamento Facilitado"),
        "stat_card_3_number": get_outlet_setting("stat_card_3_number", "Até 50%"),
        "stat_card_3_label": get_outlet_setting("stat_card_3_label", "Abaixo da Tabela"),
        "stat_card_4_number": get_outlet_setting("stat_card_4_number", "100%"),
        "stat_card_4_label": get_outlet_setting("stat_card_4_label", "Revisados e com Garantia"),
    }

    from services.outlet_specs import get_all_canonical_specs
    from services.pricing_lock_service import get_channel_admin_lock_context
    from services.user_permission_service import user_has_permission_check
    from routes.helpers import current_user
    canonical_models = get_all_canonical_specs()
    me_user = current_user()
    lock_ctx = get_channel_admin_lock_context("outlet", me_user, items)
    can_outlet_header_v2 = user_has_permission_check(me_user, "outlet_header_v2")
    can_assembly_flag = user_has_permission_check(me_user, "outlet_assembly_flag")
    can_price_history = user_has_permission_check(me_user, "product_price_history")
    is_super_admin = ((me_user or {}).get("username") or "").strip().lower() in ("jam", "fauzer")

    return render_template(
        "outlet/admin.html", items=items, total_qty=total_qty, total_active=total_active,
        total_revenue=total_potential_revenue, settings=settings, current_status=status_filter,
        search_query=search, canonical_models=canonical_models,
        can_outlet_header_v2=can_outlet_header_v2, can_assembly_flag=can_assembly_flag,
        can_price_history=can_price_history, is_super_admin=is_super_admin, **lock_ctx,
    )


@outlet_bp.route("/admin/outlet/save", methods=["POST"])
@login_required
@roles_required("admin", "support")
def save_item():
    """Salva ou atualiza um item no catálogo do Outlet."""
    try:
        item_id = request.form.get("item_id")
        item_id = int(item_id) if item_id and item_id.isdigit() else None
        existing = get_outlet_item_by_id_or_slug(item_id) if item_id else None

        # Galeria de fotos adicionais
        gallery_raw = request.form.get("images_gallery", "[]")
        try:
            gallery = json.loads(gallery_raw) if gallery_raw else []
        except Exception:
            gallery = [img.strip() for img in gallery_raw.split("\n") if img.strip()]

        # Ficha técnica JSON (preserva specs_json existente quando não enviado pelo modal)
        specs_raw = request.form.get("specs_json")
        if specs_raw:
            try:
                specs = json.loads(specs_raw)
            except Exception:
                specs = dict(existing.get("specs_json", {})) if existing and isinstance(existing.get("specs_json"), dict) else {}
        else:
            specs = dict(existing.get("specs_json", {})) if existing and isinstance(existing.get("specs_json"), dict) else {}

        # Variações de preço por cor (color_prices_json enviado pelo modal de edição)
        color_prices_raw = request.form.get("color_prices_json")
        if color_prices_raw is not None:
            try:
                parsed_cp = json.loads(color_prices_raw)
                if isinstance(parsed_cp, list):
                    specs["color_prices"] = parsed_cp
            except Exception as cp_err:
                logger.warning("Aviso ao fazer parse de color_prices_json: %s", cp_err)

        # Aviso destacado no catálogo e observação no WhatsApp por produto
        for meta_key in ("catalog_notice", "whatsapp_note"):
            if meta_key in request.form:
                meta_val = (request.form.get(meta_key) or "").strip()
                if meta_val:
                    specs[meta_key] = meta_val
                else:
                    specs.pop(meta_key, None)

        data = {
            "name": request.form.get("name"),
            "slug": slugify(request.form.get("slug") or request.form.get("name")),
            "category": request.form.get("category"),
            "condition": request.form.get("condition") or (existing.get("condition") if existing else "Na caixa"),
            "color": request.form.get("color"),
            "price_original": request.form.get("price_original"),
            "price_outlet": request.form.get("price_outlet"),
            "installment_12": request.form.get("installment_12"),
            "installment_18": request.form.get("installment_18"),
            "installments_text": request.form.get("installments_text"),
            "stock_qty": request.form.get("stock_qty"),
            "location": request.form.get("location") or (existing.get("location") if existing else "GALPÃO MAJ"),
            "badge": request.form.get("badge") if request.form.get("badge") is not None else (existing.get("badge") if existing else ""),
            "description": request.form.get("description"),
            "image_main": request.form.get("image_main"),
            "images_gallery": gallery,
            "specs_json": specs,
            "status": request.form.get("status") or (existing.get("status") if existing else "active"),
            "show_on_demand": request.form.get("show_on_demand") in ["1", "true", "on", True],
            "show_color_prices": request.form.get("show_color_prices") in ["1", "true", "on", True],
            "is_best_seller": request.form.get("is_best_seller") in ["1", "true", "on", True],
            "sort_order": request.form.get("sort_order") if request.form.get("sort_order") is not None else (existing.get("sort_order", 0) if existing else 0),
            "notes": request.form.get("notes") if request.form.get("notes") is not None else (existing.get("notes") if existing else ""),
        }
        from routes.helpers import current_user
        from services.user_permission_service import user_has_permission_check
        if user_has_permission_check(current_user(), "outlet_assembly_flag"):
            data["assembly_optional"] = request.form.get("assembly_optional") in ["1", "true", "on", True]
            data["assembly_fee"] = request.form.get("assembly_fee") or 300.0
        elif existing:
            data["assembly_optional"] = existing.get("assembly_optional", True)
            data["assembly_fee"] = existing.get("assembly_fee", 300.0)
        from services.pricing_lock_service import enforce_channel_price_lock
        price_locked_applied = enforce_channel_price_lock("outlet", data, existing)

        # Upload de foto principal se enviada via arquivo
        if "main_image_file" in request.files:
            f = request.files["main_image_file"]
            if f and f.filename:
                try:
                    from services.image_optimizer_service import optimize_uploaded_file
                    saved_webp = optimize_uploaded_file(f, UPLOAD_OUTLET_DIR, filename_prefix=f"main_{slugify(data['name'])}")
                    data["image_main"] = f"/static/img/outlet/uploads/{saved_webp}"
                except Exception as upload_err:
                    logger.warning("Falha ao salvar no disco (%s). Convertendo para Base64 Data URL.", upload_err)
                    try:
                        f.seek(0)
                        raw_bytes = f.read()
                        mime = f.mimetype or "image/jpeg"
                        b64_str = base64.b64encode(raw_bytes).decode("utf-8")
                        data["image_main"] = f"data:{mime};base64,{b64_str}"
                    except Exception as b64_err:
                        logger.error("Erro ao converter arquivo para Base64 Data URL: %s", b64_err)

        ok_hier, msg_hier = validate_channel_write(
            "outlet",
            slug=data.get("slug") or "",
            name=data.get("name") or "",
            is_create=not bool(item_id),
        )
        if not ok_hier:
            flash(msg_hier, "warning")
            return redirect(url_for("outlet.admin_outlet"))

        from routes.helpers import current_user as _get_curr_user
        _actor = ((_get_curr_user() or {}).get("username") or "Admin").strip()
        saved_id = save_outlet_item(data, item_id=item_id, price_source="manual_edit", changed_by=_actor)
        audit("save_outlet_item", f"Item Outlet ID={saved_id} ({data['name']}) salvo com sucesso")
        flash(f"Produto '{data['name']}' salvo com sucesso no Outlet!", "success")
    except Exception as e:
        logger.exception("Erro ao salvar item no Outlet: %s", e)
        flash(f"Ocorreu um erro ao salvar o produto: {str(e)}", "danger")

    return redirect(url_for("outlet.admin_outlet"))


@outlet_bp.route("/admin/outlet/toggle-on-demand/<int:item_id>", methods=["POST"])
@login_required
@roles_required("admin", "support")
def toggle_on_demand(item_id):
    """Ativa ou desativa a exibição do produto como Sob Encomenda se o estoque estiver zerado."""
    from services.outlet_service import toggle_outlet_show_on_demand
    new_val = toggle_outlet_show_on_demand(item_id)
    audit("toggle_outlet_on_demand", f"Item ID={item_id} show_on_demand alterado para {new_val}")
    if request.is_json or request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return jsonify({"success": True, "show_on_demand": new_val})
    flash("Disponibilidade sob encomenda atualizada com sucesso!", "success")
    return redirect(url_for("outlet.admin_outlet"))


@outlet_bp.route("/admin/outlet/toggle-best-seller/<int:item_id>", methods=["POST"])
@login_required
@roles_required("admin", "support")
def toggle_best_seller(item_id):
    """Alterna o destaque de Mais Vendido do produto no catálogo Outlet."""
    from services.outlet_service import toggle_outlet_best_seller
    new_val = toggle_outlet_best_seller(item_id)
    audit("toggle_outlet_best_seller", f"Item Outlet ID={item_id} is_best_seller alterado para {new_val}")
    if request.is_json or request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return jsonify({"success": True, "is_best_seller": new_val})
    flash("Destaque Mais Vendido atualizado com sucesso!", "success")
    return redirect(url_for("outlet.admin_outlet"))


@outlet_bp.route("/admin/outlet/status/<int:item_id>", methods=["POST"])
@login_required
@roles_required("admin", "support")
def toggle_status(item_id):
    """Governança M-One: status é estritamente gerenciado na Central de Produtos."""
    msg = "A governança de ativação/inativação de produtos nos canais agora é exclusiva da Central de Produtos (/admin/central-produtos)."
    if request.is_json or request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return jsonify({"success": False, "error": msg, "redirect": url_for("product_hub.index")}), 400
    flash(msg, "warning")
    return redirect(url_for("outlet.admin_outlet"))


@outlet_bp.route("/admin/outlet/delete/<int:item_id>", methods=["POST"])
@login_required
@roles_required("admin", "support")
def delete_item(item_id):
    """Exclui um item do Outlet."""
    item = get_outlet_item_by_id_or_slug(item_id)
    name = item.get("name") if item else str(item_id)
    delete_outlet_item(item_id)
    audit("delete_outlet_item", f"Item Outlet ID={item_id} ({name}) excluído")
    flash(f"Item '{name}' removido do Outlet com sucesso.", "info")
    return redirect(url_for("outlet.admin_outlet"))


@outlet_bp.route("/admin/outlet/settings", methods=["POST"])
@login_required
@roles_required("admin", "support")
def update_settings():
    """Atualiza as configurações do WhatsApp e textos do Outlet."""
    set_outlet_setting("whatsapp_number", request.form.get("whatsapp_number", "").strip())
    set_outlet_setting("whatsapp_message", request.form.get("whatsapp_message", "").strip())
    set_outlet_setting("whatsapp_floating_message", request.form.get("whatsapp_floating_message", "").strip())
    set_outlet_setting("outlet_title", request.form.get("outlet_title", "").strip())
    set_outlet_setting("outlet_subtitle", request.form.get("outlet_subtitle", "").strip())
    set_outlet_setting("outlet_urgency_text", request.form.get("outlet_urgency_text", "").strip())
    set_outlet_setting("stat_card_1_label", request.form.get("stat_card_1_label", "").strip() or "Modelos Disponíveis")
    set_outlet_setting("stat_card_2_number", request.form.get("stat_card_2_number", "").strip() or "18X")
    set_outlet_setting("stat_card_2_label", request.form.get("stat_card_2_label", "").strip() or "Parcelamento Facilitado")
    set_outlet_setting("stat_card_3_number", request.form.get("stat_card_3_number", "").strip() or "Até 50%")
    set_outlet_setting("stat_card_3_label", request.form.get("stat_card_3_label", "").strip() or "Abaixo da Tabela")
    set_outlet_setting("stat_card_4_number", request.form.get("stat_card_4_number", "").strip() or "100%")
    set_outlet_setting("stat_card_4_label", request.form.get("stat_card_4_label", "").strip() or "Revisados e com Garantia")

    audit("update_outlet_settings", "Configurações gerais e cards de estatísticas do Outlet MAJ atualizadas")
    flash("Configurações do Outlet salvas com sucesso!", "success")
    return redirect(url_for("outlet.admin_outlet"))


@outlet_bp.route("/admin/outlet/sync", methods=["POST"])
@login_required
@roles_required("admin", "support")
def sync_outlet():
    """Dispara a sincronização entre a tabela CSV e o banco de dados Supabase."""
    try:
        from services.outlet_service import sync_outlet_from_csv
        from services.pricing_sheet_sync_service import sync_outlet_prices_from_sheet
        result = sync_outlet_from_csv()
        sheet_res = sync_outlet_prices_from_sheet()
        audit(
            "sync_outlet_catalog",
            f"Sincronização manual do catálogo de Outlet: {result.get('synced_count', 0)} modelos, estoque {result.get('total_stock', 0)} | Planilha Varejopromoção: {sheet_res.get('updated_count', 0)} preço(s) atualizado(s)"
        )
        flash(
            f"Catálogo do Outlet sincronizado com sucesso! {result.get('synced_count', 0)} modelos atualizados ({result.get('total_stock', 0)} veículos em estoque). Planilha Varejopromoção: {sheet_res.get('updated_count', 0)} preço(s) atualizado(s).",
            "success"
        )
    except Exception as e:
        logger.exception("Erro ao sincronizar outlet: %s", e)
        flash(f"Erro ao sincronizar catálogo do Outlet: {e}", "danger")
    return redirect(url_for("outlet.admin_outlet"))


@outlet_bp.route("/admin/outlet/spreadsheet")
@login_required
@roles_required("admin", "support", "finance")
def view_spreadsheet():
    """Retorna a planilha/tabela CSV oficial do Outlet para visualização direta no navegador."""
    from flask import Response, send_file
    import urllib.request

    csv_path = BASE_DIR / "uploads" / "outlet" / "tabela_precos_outlet.csv"
    if csv_path.exists():
        return send_file(
            str(csv_path),
            mimetype="text/csv; charset=utf-8",
            as_attachment=False,
            download_name="tabela_precos_outlet.csv"
        )

    # Fallback seguro para Vercel Serverless buscando diretamente do repositório
    try:
        url = "https://raw.githubusercontent.com/marketingmajv/MOne/main/uploads/outlet/tabela_precos_outlet.csv"
        with urllib.request.urlopen(url, timeout=10) as resp:
            content = resp.read()
        return Response(
            content,
            mimetype="text/csv; charset=utf-8",
            headers={"Content-Disposition": "inline; filename=tabela_precos_outlet.csv"}
        )
    except Exception as e:
        logger.warning("Não foi possível carregar o CSV do Outlet: %s", e)
        flash("Arquivo de planilha oficial do Outlet não encontrado no momento.", "warning")
        return redirect(url_for("outlet.admin_outlet"))


@outlet_bp.route("/cron/outlet-sync", methods=["GET", "POST"])
@outlet_bp.route("/admin/outlet/cron-sync", methods=["GET", "POST"])
@outlet_bp.route("/api/cron/outlet-sync", methods=["GET", "POST"])
def cron_sync_outlet():
    """
    Endpoint executado automaticamente a cada hora via Vercel Cron (0 * * * *).
    Executa a mesma rotina de sincronização do botão 'Sync CSV',
    atualizando estoques e preços sem resetar o banco de dados.
    """
    cron_secret = os.environ.get("CRON_SECRET")
    if cron_secret:
        auth_header = request.headers.get("Authorization", "")
        from routes.helpers import current_user
        u = current_user()
        is_admin = bool(u and u.get("role") in ("admin", "support"))
        if auth_header != f"Bearer {cron_secret}" and not is_admin:
            return jsonify({"status": "error", "message": "Não autorizado"}), 401
    try:
        from services.outlet_service import sync_outlet_from_csv
        from services.pricing_sheet_sync_service import sync_outlet_prices_from_sheet
        result = sync_outlet_from_csv()
        sheet_res = sync_outlet_prices_from_sheet()
        logger.info("[Vercel Cron Outlet] Sincronização horária executada com sucesso: %s | sheet=%s", result, sheet_res)
        audit(
            "cron_sync_outlet",
            f"Sincronização automática horária do Outlet: {result.get('synced_count', 0)} modelos, estoque {result.get('total_stock', 0)} | Planilha: {sheet_res.get('updated_count', 0)} preço(s) atualizado(s)"
        )
        return jsonify({
            "status": "success",
            "message": "Outlet sincronizado com sucesso",
            "synced_count": result.get("synced_count", 0),
            "total_stock": result.get("total_stock", 0),
            "sheet_updated_count": sheet_res.get("updated_count", 0),
        }), 200
    except Exception as e:
        logger.exception("[Vercel Cron Outlet] Erro na sincronização horária: %s", e)
        return jsonify({
            "status": "error",
            "message": str(e)
        }), 500




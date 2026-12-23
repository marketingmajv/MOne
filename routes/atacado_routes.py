"""
M-One MAJ Atacado Blueprint (routes/atacado_routes.py)
Rotas do Catálogo de Atacado (Venda Exclusiva CNPJ) e Painel Administrativo.
Independente do módulo Outlet.
"""

import json
import logging
import os
import re
from pathlib import Path
from flask import Blueprint, render_template, request, redirect, url_for, flash, jsonify
from routes.helpers import login_required, roles_required, audit
from services.atacado_service import (
    ensure_atacado_schema,
    get_all_atacado_items,
    get_atacado_item_by_id_or_slug,
    save_atacado_item,
    delete_atacado_item,
    get_atacado_setting,
    set_atacado_setting,
    sync_atacado_catalog,
    slugify,
)
from services.product_hierarchy_guard import filter_channel_items, validate_channel_write
from services.atacado_enrichment_service import (
    enrich_atacado_items,
    extract_canonical_tech_specs,
    sync_atacado_to_canonical_model,
)
from services.campaign_thumb_service import enrich_items_with_effective_thumbs
_enrich_atacado_v2_items = enrich_atacado_items

logger = logging.getLogger(__name__)

atacado_bp = Blueprint("atacado", __name__)
BASE_DIR = Path(__file__).resolve().parent.parent

if os.environ.get("VERCEL"):
    UPLOAD_ATACADO_DIR = Path("/tmp/uploads/atacado")
else:
    UPLOAD_ATACADO_DIR = BASE_DIR / "static" / "img" / "atacado" / "uploads"

try:
    UPLOAD_ATACADO_DIR.mkdir(parents=True, exist_ok=True)
except Exception as e:
    logger.debug("Upload atacado dir mkdir warning: %s", e)


# -------------------------------------------------------------------------
# ROTAS PÚBLICAS DO CATÁLOGO MAJ ATACADO (CNPJ)
# -------------------------------------------------------------------------

def _render_atacado_v3_catalog(show_prices: bool = True):
    """Renderiza a Versão Oficial V3 do Catálogo Atacado B2B (com ou sem preços)."""
    ensure_atacado_schema()
    items = enrich_items_with_effective_thumbs(
        enrich_atacado_items(filter_channel_items("atacado", get_all_atacado_items(status="active", only_available=True))),
        channel="atacado"
    )
    raw_wa = get_atacado_setting("whatsapp_number", "5527996051538")
    whatsapp_number = re.sub(r"\D", "", str(raw_wa)) or "5527996051538"
    
    title = get_atacado_setting("atacado_title", "MAJ ATACADO MOBILIDADE")
    if show_prices:
        whatsapp_message = get_atacado_setting(
            "whatsapp_message",
            "Olá! Tenho interesse no modelo {model} no {campanha} (CNPJ) por {price} (valor a partir de 3 unidades). Gostaria de solicitar uma cotação/pedido."
        ).replace("{campanha}", title)
        subtitle = get_atacado_setting(
            "atacado_subtitle",
            "Catálogo Oficial de Atacado • Modelos Elétricos com Condições e Preços Exclusivos para CNPJ"
        )
    else:
        whatsapp_message = "Olá! Tenho interesse no modelo {model} no Catálogo de Atacado MAJ Mobilidade (CNPJ). Gostaria de solicitar uma cotação."
        subtitle = "Catálogo Oficial de Atacado • Mostruário CNPJ para Revendedores e Frotas"

    whatsapp_floating_message = get_atacado_setting(
        "whatsapp_floating_message",
        "Olá! Estou navegando no {campanha} (CNPJ) e gostaria de falar com um consultor comercial de vendas no atacado."
    ).replace("{campanha}", title)
    urgency_text = get_atacado_setting(
        "atacado_urgency_text",
        "CONDIÇÕES EXCLUSIVAS PARA REVENDEDORES E CNPJ • MODELOS A PRONTA ENTREGA"
    )
    min_qty_text = get_atacado_setting(
        "atacado_min_qty_text",
        "Valor a partir de 3 unidades"
    )
    all_categories = sorted(list({i.get("category") for i in items if i.get("category")}))

    return render_template(
        "atacado/catalog_v3.html",
        items=items,
        whatsapp_number=whatsapp_number,
        whatsapp_message=whatsapp_message,
        whatsapp_floating_message=whatsapp_floating_message,
        title=title,
        subtitle=subtitle,
        urgency_text=urgency_text,
        min_qty_text=min_qty_text,
        all_categories=all_categories,
        show_prices=show_prices,
    )


def _render_atacado_v1_catalog(show_prices: bool = True):
    """Renderiza a Versão Guardada V1 (Legada) do Catálogo Atacado B2B (com ou sem preços)."""
    ensure_atacado_schema()
    category = request.args.get("categoria", "").strip()
    search = request.args.get("busca", "").strip()

    items = enrich_items_with_effective_thumbs(
        filter_channel_items("atacado", get_all_atacado_items(status="active", search=search if search else None, only_available=True)),
        channel="atacado"
    )
    if category and category != "all":
        items = [i for i in items if category.lower() in (i.get("category") or "").lower()]

    raw_wa = get_atacado_setting("whatsapp_number", "5527996051538")
    whatsapp_number = re.sub(r"\D", "", str(raw_wa)) or "5527996051538"

    title = get_atacado_setting("atacado_title", "MAJ ATACADO MOBILIDADE (V1 Guardada)")
    if show_prices:
        whatsapp_message = get_atacado_setting(
            "whatsapp_message",
            "Olá! Tenho interesse no modelo {model} no {campanha} (CNPJ) por {price} (valor a partir de 3 unidades). Gostaria de solicitar uma cotação/pedido."
        ).replace("{campanha}", title)
        subtitle = get_atacado_setting(
            "atacado_subtitle",
            "Catálogo Oficial de Atacado • Modelos Elétricos com Condições e Preços Exclusivos para CNPJ"
        )
    else:
        whatsapp_message = "Olá! Tenho interesse no modelo {model} no Catálogo de Atacado MAJ Mobilidade (CNPJ). Gostaria de solicitar uma cotação."
        subtitle = "Catálogo Oficial de Atacado • Mostruário CNPJ para Revendedores e Frotas"

    whatsapp_floating_message = get_atacado_setting(
        "whatsapp_floating_message",
        "Olá! Estou navegando no {campanha} (CNPJ) e gostaria de falar com um consultor comercial de vendas no atacado."
    ).replace("{campanha}", title)
    total_vehicles = sum(int(i.get("stock_qty") or 0) for i in items)
    urgency_text = get_atacado_setting(
        "atacado_urgency_text",
        "CONDIÇÕES EXCLUSIVAS PARA REVENDEDORES E CNPJ • MODELOS A PRONTA ENTREGA"
    )
    min_qty_text = get_atacado_setting("atacado_min_qty_text", "Valor a partir de 3 unidades")
    all_categories = sorted(list({i.get("category") for i in items if i.get("category")}))

    return render_template(
        "atacado/catalog.html",
        items=items,
        whatsapp_number=whatsapp_number,
        whatsapp_message=whatsapp_message,
        whatsapp_floating_message=whatsapp_floating_message,
        title=title,
        subtitle=subtitle,
        urgency_text=urgency_text,
        min_qty_text=min_qty_text,
        all_categories=all_categories,
        total_vehicles=total_vehicles,
        show_prices=show_prices,
    )


# --- ROTAS OFICIAIS (VERSÃO V3) ---

@atacado_bp.route("/atacado")
@atacado_bp.route("/catalogo-cnpj")
@atacado_bp.route("/atacado/v3")
@atacado_bp.route("/catalogo-cnpj/v3")
def catalog():
    """Catálogo Oficial MAJ Atacado CNPJ (V3 Oficial)."""
    sem_preco = request.args.get("sem_preco", "").lower() in ["1", "true", "sim", "yes"] or request.args.get("hide_prices", "").lower() in ["1", "true", "sim", "yes"]
    return _render_atacado_v3_catalog(show_prices=not sem_preco)


@atacado_bp.route("/atacado/sem-preco")
@atacado_bp.route("/atacado-sem-preco")
@atacado_bp.route("/atacado/catalogo-sem-preco")
@atacado_bp.route("/catalogo-cnpj/sem-preco")
def catalog_no_prices():
    """Catálogo Oficial MAJ Atacado CNPJ sem Exibição de Preços (V3 Oficial)."""
    return _render_atacado_v3_catalog(show_prices=False)


# --- ROTAS GUARDADAS (VERSÃO V1 / LEGADO) ---

@atacado_bp.route("/atacado/v1")
@atacado_bp.route("/atacado/legado")
@atacado_bp.route("/catalogo-cnpj/v1")
@atacado_bp.route("/catalogo-cnpj/legado")
def catalog_v1():
    """Versão Guardada V1 (Legada) do Catálogo MAJ Atacado CNPJ."""
    sem_preco = request.args.get("sem_preco", "").lower() in ["1", "true", "sim", "yes"] or request.args.get("hide_prices", "").lower() in ["1", "true", "sim", "yes"]
    return _render_atacado_v1_catalog(show_prices=not sem_preco)


@atacado_bp.route("/atacado/v1/sem-preco")
@atacado_bp.route("/atacado/legado/sem-preco")
@atacado_bp.route("/catalogo-cnpj/v1/sem-preco")
@atacado_bp.route("/catalogo-cnpj/legado/sem-preco")
def catalog_v1_no_prices():
    """Versão Guardada V1 (Legada) do Catálogo MAJ Atacado CNPJ sem Exibição de Preços."""
    return _render_atacado_v1_catalog(show_prices=False)



# --- CONSULTA INTERNA V2 ---

@atacado_bp.route("/atacado/v2")
@atacado_bp.route("/catalogo-cnpj/v2")
@atacado_bp.route("/atacado/v2-preview")
def catalog_v2():
    """Visualização da V2 para consulta interna/local (?preview=1 ou /atacado/v2-preview)."""
    if not request.args.get("preview") and request.path != "/atacado/v2-preview":
        return redirect(url_for("atacado.catalog"), code=302)
    ensure_atacado_schema()
    items = enrich_items_with_effective_thumbs(
        enrich_atacado_items([i for i in filter_channel_items("atacado", get_all_atacado_items(status="active", only_available=True)) if float(i.get("price_outlet") or 0) > 0]),
        channel="atacado"
    )
    raw_wa = get_atacado_setting("whatsapp_number", "5527996051538")
    return render_template(
        "atacado/catalog_v2.html", items=items,
        track_campeoes=[i for i in items if i.get("track") == "campeoes"],
        track_entrada=[i for i in items if i.get("track") == "entrada"],
        track_autonomia=[i for i in items if i.get("track") == "autonomia"],
        whatsapp_number=re.sub(r"\D", "", str(raw_wa)) or "5527996051538",
        min_qty_text=get_atacado_setting("atacado_min_qty_text", "Valor a partir de 3 unidades"),
        title="MAJ ATACADO B2B • CONSULTA V2",
        subtitle="Condições Exclusivas para Revendedores & Lojistas CNPJ",
        total_vehicles=sum(int(i.get("stock_qty") or 0) for i in items)
    )


@atacado_bp.route("/atacado/<identifier>")
def product_detail(identifier):
    """Detalhes de um produto de atacado (JSON ou redirecionamento)."""
    item = get_atacado_item_by_id_or_slug(identifier)
    if not item:
        if request.headers.get("X-Requested-With") == "XMLHttpRequest" or request.args.get("format") == "json":
            return jsonify({"success": False, "error": "Produto de atacado não encontrado"}), 404
        flash("Produto não encontrado no Atacado.", "warning")
        return redirect(url_for("atacado.catalog"))
    item = enrich_items_with_effective_thumbs([item], channel="atacado")[0]

    if request.headers.get("X-Requested-With") == "XMLHttpRequest" or request.args.get("format") == "json":
        return jsonify({"success": True, "item": item})

    return redirect(url_for("atacado.catalog"))


# -------------------------------------------------------------------------
# ROTAS DO PAINEL ADMINISTRATIVO ATACADO (M-ONE)
# -------------------------------------------------------------------------

@atacado_bp.route("/admin/atacado")
@login_required
@roles_required("admin", "support", "finance")
def admin_atacado():
    """Painel de Gerenciamento do Catálogo MAJ Atacado."""
    ensure_atacado_schema()
    status_filter = request.args.get("status", "all")
    search = request.args.get("q", "").strip()

    items = get_all_atacado_items(status=status_filter if status_filter != "all" else None, search=search)
    items = enrich_items_with_effective_thumbs(enrich_atacado_items(items), channel="atacado")
    # Diretriz 03: Apenas produtos habilitados para o Atacado na Central (não descontinuados e sync_atacado=True)
    items = filter_channel_items("atacado", items)
    
    total_qty = sum(int(i.get("stock_qty") or 0) for i in items)
    total_potential_revenue = sum(float(i.get("price_outlet") or 0) * int(i.get("stock_qty") or 0) for i in items)

    settings = {
        "whatsapp_number": get_atacado_setting("whatsapp_number", "5527996051538"),
        "whatsapp_message": get_atacado_setting("whatsapp_message", "Olá! Tenho interesse no modelo {model} no Atacado MAJ Mobilidade (CNPJ) por {price} (valor a partir de 3 unidades). Gostaria de solicitar uma cotação/pedido."),
        "whatsapp_floating_message": get_atacado_setting("whatsapp_floating_message", "Olá! Estou navegando no Catálogo MAJ Atacado (CNPJ) e gostaria de falar com um consultor comercial de vendas no atacado."),
        "atacado_title": get_atacado_setting("atacado_title", "MAJ ATACADO MOBILIDADE"),
        "atacado_subtitle": get_atacado_setting("atacado_subtitle", "Catálogo Oficial de Atacado • Veículos Elétricos com Preços Exclusivos para CNPJ"),
        "atacado_urgency_text": get_atacado_setting("atacado_urgency_text", "CONDIÇÕES EXCLUSIVAS PARA REVENDEDORES E CNPJ • ESTOQUE À PRONTA ENTREGA"),
        "atacado_min_qty_text": get_atacado_setting("atacado_min_qty_text", "Valor a partir de 3 unidades")
    }

    from services.pricing_lock_service import get_channel_admin_lock_context
    from services.user_permission_service import user_has_permission_check
    from routes.helpers import current_user
    me_user = current_user()
    lock_ctx = get_channel_admin_lock_context("atacado", me_user, items)
    can_atacado_header_v2 = user_has_permission_check(me_user, "atacado_header_v2")
    can_price_history = user_has_permission_check(me_user, "product_price_history")
    is_super_admin = ((me_user or {}).get("username") or "").strip().lower() in ("jam", "fauzer")

    return render_template(
        "atacado/admin.html",
        items=items,
        settings=settings,
        total_qty=total_qty,
        total_revenue=total_potential_revenue,
        status_filter=status_filter,
        search=search,
        can_atacado_header_v2=can_atacado_header_v2,
        can_price_history=can_price_history,
        is_super_admin=is_super_admin,
        **lock_ctx,
    )


@atacado_bp.route("/admin/atacado/sync", methods=["POST"])
@login_required
@roles_required("admin", "support", "finance")
def admin_atacado_sync():
    """Sincroniza automaticamente os estoques COLVIX + MAJ e Preços Atacado."""
    try:
        res = sync_atacado_catalog()
        audit("atacado.sync", f"Sincronização de Atacado executada: {res['total_models']} modelos, {res['total_stock']} unidades no estoque.")
        flash(f"Sincronização do Atacado concluída! {res['total_models']} modelos atualizados ({res['total_stock']} veículos em estoque). {res['colvix_sold_units_excluded']} unidades vendidas foram desconsideradas.", "success")
    except Exception as e:
        flash(f"Erro ao sincronizar planilhas de atacado: {str(e)}", "danger")
    return redirect(url_for("atacado.admin_atacado"))


@atacado_bp.route("/admin/atacado/canonical-specs/<path:slug>", methods=["GET"])
@login_required
@roles_required("admin", "support", "finance")
def admin_atacado_canonical_specs(slug):
    """Retorna a ficha técnica canônica vinculada pelo slug ou nome do modelo."""
    name_hint = request.args.get("name", "").strip()
    specs = extract_canonical_tech_specs(slug=slug, name=name_hint)
    return jsonify({"success": True, "canonical_specs": specs}), 200


@atacado_bp.route("/admin/atacado/save", methods=["POST"])
@login_required
@roles_required("admin", "support", "finance")
def admin_atacado_save():
    """Cria ou edita um produto no catálogo de atacado e sincroniza especificações canônicas."""
    try:
        item_id = request.form.get("item_id")
        item_id = int(item_id) if item_id and item_id.isdigit() else None
        existing_item = get_atacado_item_by_id_or_slug(item_id) if item_id else None

        gallery_input = request.form.get("images_gallery")
        if gallery_input and isinstance(gallery_input, str) and gallery_input.strip().startswith("["):
            try:
                gallery_imgs = json.loads(gallery_input)
            except Exception:
                gallery_imgs = request.form.getlist("images_gallery_existing")
        else:
            gallery_imgs = request.form.getlist("images_gallery_existing")

        uploaded_files = request.files.getlist("gallery_files")
        if uploaded_files:
            from services.image_optimizer_service import optimize_uploaded_file
            for file in uploaded_files:
                if file and file.filename:
                    saved_webp = optimize_uploaded_file(file, UPLOAD_ATACADO_DIR, filename_prefix=slugify(Path(file.filename).stem))
                    rel_path = f"/static/img/atacado/uploads/{saved_webp}"
                    gallery_imgs.append(rel_path)

        main_img = request.form.get("image_main") or request.form.get("image_main_selected")
        if not main_img and gallery_imgs:
            main_img = gallery_imgs[0]

        existing_specs = existing_item.get("specs_json") if existing_item else {}
        synced_specs = sync_atacado_to_canonical_model(request.form.to_dict(), existing_specs=existing_specs)

        data = {
            "name": request.form.get("name"),
            "slug": request.form.get("slug"),
            "category": request.form.get("category") or (existing_item.get("category") if existing_item else "Atacado CNPJ"),
            "condition": request.form.get("condition") or (existing_item.get("condition") if existing_item else "Novo"),
            "color": request.form.get("color", ""),
            "price_original": request.form.get("price_original") or (existing_item.get("price_original") if existing_item else 0),
            "price_outlet": request.form.get("price_outlet"),
            "price_atacado_plus": request.form.get("price_atacado_plus"),
            "installment_12": request.form.get("installment_12"),
            "installment_18": request.form.get("installment_18"),
            "stock_qty": request.form.get("stock_qty"),
            "show_on_demand": request.form.get("show_on_demand") in ["1", "true", "on", True],
            "is_best_seller": request.form.get("is_best_seller") in ["1", "true", "on", True],
            "location": request.form.get("location") or (existing_item.get("location") if existing_item else "GALPÃO M-ONE / GALPÃO MAJ"),
            "badge": request.form.get("badge") or request.form.get("differentiator"),
            "specs_json": synced_specs,
            "description": request.form.get("description"),
            "image_main": main_img,
            "images_gallery": gallery_imgs,
            "status": request.form.get("status") or (existing_item.get("status") if existing_item else "active"),
            "notes": request.form.get("notes")
        }

        ok_hier, msg_hier = validate_channel_write(
            "atacado",
            slug=data.get("slug") or "",
            name=data.get("name") or "",
            is_create=not bool(item_id),
        )
        if not ok_hier:
            if request.is_json or request.headers.get("X-Requested-With") == "XMLHttpRequest":
                return jsonify({"success": False, "error": msg_hier}), 403
            flash(msg_hier, "warning")
            return redirect(url_for("atacado.admin_atacado"))

        from services.pricing_lock_service import enforce_channel_price_lock
        enforce_channel_price_lock("atacado", data, existing_item)

        from routes.helpers import current_user as _get_curr_user
        _actor = ((_get_curr_user() or {}).get("username") or "Admin").strip()
        saved_id = save_atacado_item(data, item_id=item_id, price_source="manual_edit", changed_by=_actor)
        audit("save_atacado_item", f"Item Atacado ID={saved_id} ({data['name']}) salvo e sincronizado com base canônica")
        if request.is_json or request.headers.get("X-Requested-With") == "XMLHttpRequest":
            return jsonify({"success": True, "item_id": saved_id, "name": data["name"]})
        flash(f"Produto Atacado '{data['name']}' e Ficha Técnica Canônica salvos com sucesso.", "success")
    except Exception as e:
        if request.is_json or request.headers.get("X-Requested-With") == "XMLHttpRequest":
            return jsonify({"success": False, "error": str(e)}), 400
        flash(f"Erro ao salvar produto de atacado: {str(e)}", "danger")

    return redirect(url_for("atacado.admin_atacado"))


@atacado_bp.route("/admin/atacado/toggle-on-demand/<int:item_id>", methods=["POST"])
@login_required
@roles_required("admin", "support")
def admin_atacado_toggle_on_demand(item_id):
    """Ativa ou desativa a exibição do produto como Sob Encomenda se o estoque estiver zerado."""
    from services.atacado_service import toggle_atacado_show_on_demand
    new_val = toggle_atacado_show_on_demand(item_id)
    audit("toggle_atacado_on_demand", f"Item Atacado ID={item_id} show_on_demand alterado para {new_val}")
    if request.is_json or request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return jsonify({"success": True, "show_on_demand": new_val})
    flash("Disponibilidade sob encomenda atualizada com sucesso!", "success")
    return redirect(url_for("atacado.admin_atacado"))


@atacado_bp.route("/admin/atacado/toggle-best-seller/<int:item_id>", methods=["POST"])
@login_required
@roles_required("admin", "support")
def admin_atacado_toggle_best_seller(item_id):
    """Alterna o destaque de Mais Vendido do produto no catálogo de atacado."""
    from services.atacado_service import toggle_atacado_best_seller
    new_val = toggle_atacado_best_seller(item_id)
    audit("toggle_atacado_best_seller", f"Item Atacado ID={item_id} is_best_seller alterado para {new_val}")
    if request.is_json or request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return jsonify({"success": True, "is_best_seller": new_val})
    flash("Destaque Mais Vendido atualizado!", "success")
    return redirect(url_for("atacado.admin_atacado"))


@atacado_bp.route("/admin/atacado/status/<int:item_id>", methods=["POST"])
@login_required
@roles_required("admin", "support")
def admin_atacado_status(item_id):
    """Governança M-One: status é estritamente gerenciado na Central de Produtos."""
    msg = "A governança de ativação/inativação de produtos nos canais agora é exclusiva da Central de Produtos (/admin/central-produtos)."
    if request.is_json or request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return jsonify({"success": False, "error": msg, "redirect": url_for("product_hub.index")}), 400
    flash(msg, "warning")
    return redirect(url_for("atacado.admin_atacado"))


@atacado_bp.route("/admin/atacado/delete/<int:item_id>", methods=["POST"])
@login_required
@roles_required("admin")
def admin_atacado_delete(item_id):
    """Exclui um produto do catálogo de atacado."""
    item = get_atacado_item_by_id_or_slug(item_id)
    if item:
        delete_atacado_item(item_id)
        audit("delete_atacado_item", f"Item Atacado ID={item_id} ({item['name']}) excluído")
        flash(f"Produto Atacado '{item['name']}' excluído.", "success")
    return redirect(url_for("atacado.admin_atacado"))


@atacado_bp.route("/admin/atacado/settings", methods=["POST"])
@login_required
@roles_required("admin", "support")
def admin_atacado_settings():
    """Salva configurações gerais do catálogo de atacado."""
    raw_wa = request.form.get("whatsapp_number", "").strip()
    clean_wa = re.sub(r"\D", "", raw_wa) or "5527996051538"
    
    set_atacado_setting("whatsapp_number", clean_wa)
    set_atacado_setting("whatsapp_message", request.form.get("whatsapp_message", "").strip())
    set_atacado_setting("whatsapp_floating_message", request.form.get("whatsapp_floating_message", "").strip())
    set_atacado_setting("atacado_title", request.form.get("atacado_title", "").strip())
    set_atacado_setting("atacado_subtitle", request.form.get("atacado_subtitle", "").strip())
    set_atacado_setting("atacado_urgency_text", request.form.get("atacado_urgency_text", "").strip())
    set_atacado_setting("atacado_min_qty_text", request.form.get("atacado_min_qty_text", "").strip() or "Valor a partir de 3 unidades")

    audit("update_atacado_settings", f"Configurações de Atacado salvas. WhatsApp: {clean_wa}")
    flash("Configurações do WhatsApp e Catálogo de Atacado salvas com sucesso.", "success")
    return redirect(url_for("atacado.admin_atacado"))

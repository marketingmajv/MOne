"""
M-One User Permissions & RBAC Service (services/user_permission_service.py)
Auditoria e Catálogo Completo de Permissões Operacionais do M-One:
- 22 permissões mapeadas divididas em 5 categorias temáticas
- Suporte a sobreposição granular por usuário (custom_permissions)
- Predefinições inteligentes por cargo (Diretoria, Financeiro, Estoque, Vendas, Suporte)
- Bypass estrito exclusivo para fundadores mestre (@jam e @fauzer)
Segregação estrita modular (< 500 linhas).
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

# Fundadores com acesso mestre irrestrito
SUPER_ADMINS = {"jam", "fauzer"}

PERMISSIONS_CATEGORIES = [
    {
        "id": "comercial",
        "label": "Comercial & Vendas",
        "icon": "💼",
        "description": "Módulos de vendas, esteira de leads, catálogos e vitrines",
    },
    {
        "id": "logistica",
        "label": "Logística & Estoque",
        "icon": "🚚",
        "description": "Controle físico de veículos, fretes e importações marítimas",
    },
    {
        "id": "financeiro",
        "label": "Financeiro & Fiscal",
        "icon": "💰",
        "description": "Controle de liquidações, quitações e inteligência tributária",
    },
    {
        "id": "governanca",
        "label": "Governança & Equipe",
        "icon": "🛡️",
        "description": "Documentos unificados, relatórios executivos e auditoria",
    },
    {
        "id": "integracoes",
        "label": "Integrações & Sistema",
        "icon": "⚙️",
        "description": "Automações 24/7, conexões de APIs, ERP Bling e infraestrutura",
    },
]

ALL_PERMISSIONS = {
    # ---------------- COMERCIAL (8) ----------------
    "copilot": {
        "category": "comercial",
        "label": "Copilot IA Assistente",
        "icon": "⚡",
        "description": "Assistente comercial inteligente e de produtos",
        "default_roles": ["admin", "support", "sales", "finance", "stock"],
    },
    "product_hub_color_visibility": {
        "category": "comercial",
        "label": "Visibilidade de Cores na Central (Beta)",
        "icon": "🧪",
        "description": "Libera o controle de cores Ativas/Ocultas por produto na Central de Produtos (delegação exclusiva Jam/Fauzer)",
        "default_roles": ["super_admin"],
        "super_admin_only": True,
    },
    "sales": {
        "category": "comercial",
        "label": "Vendas & Pedidos",
        "icon": "📈",
        "description": "Acesso ao painel de pedidos e propostas comerciais",
        "default_roles": ["admin", "support", "sales", "finance"],
    },
    "all_sales": {
        "category": "comercial",
        "label": "Ver Vendas de Toda Equipe",
        "icon": "👥",
        "description": "Se desligado, visualiza apenas os próprios pedidos",
        "default_roles": ["admin", "support", "finance"],
    },
    "custom_catalogs": {
        "category": "comercial",
        "label": "Gestão de Catálogos Personalizados",
        "icon": "📑",
        "description": "Permite clonar matrizes, configurar margem e distribuir links (/c/)",
        "default_roles": ["admin", "support"],
    },
    "outlet": {
        "category": "comercial",
        "label": "Gestão do Outlet MAJ",
        "icon": "🏷️",
        "description": "Catálogo promocional B2C e queima de estoque",
        "default_roles": ["admin", "support"],
    },
    "outlet_assembly_flag": {
        "category": "comercial",
        "label": "Flag Montagem Outlet (Beta)",
        "icon": "🧪",
        "description": "Libera a flag de montagem opcional (R$ 300,00 editável) em todos os produtos do Outlet (delegação exclusiva Jam/Fauzer)",
        "default_roles": ["super_admin"],
        "super_admin_only": True,
    },
    "atacado": {
        "category": "comercial",
        "label": "MAJ Atacado CNPJ",
        "icon": "🏢",
        "description": "Catálogo de atacado para revendedores corporativos B2B",
        "default_roles": ["admin", "support"],
    },
    "product_price_history": {
        "category": "comercial",
        "label": "Histórico de Preços (Beta)",
        "icon": "🧪",
        "description": "Exibe gráfico de evolução e histórico de alterações de preço por produto no Atacado/Varejo (delegação exclusiva Jam/Fauzer)",
        "default_roles": ["super_admin"],
        "super_admin_only": True,
    },
    "sales_price_hub": {
        "category": "comercial",
        "label": "Consulta de Preços Vendedores (Beta)",
        "icon": "🧪",
        "description": "Página somente leitura para vendedores consultarem preços, tendências, simulador e ofertas WhatsApp de Atacado e Varejo (delegação exclusiva Jam/Fauzer)",
        "default_roles": ["super_admin"],
        "super_admin_only": True,
    },
    "pricing_sheet_lock_control": {
        "category": "comercial",
        "label": "Trava de Preço Planilha (Beta)",
        "icon": "🔒",
        "description": "Liga/desliga a trava de edição manual de preço para itens sincronizados com a planilha (delegação exclusiva Jam/Fauzer)",
        "default_roles": ["super_admin"],
        "super_admin_only": True,
    },
    "pricing_sheet_alert_modal": {
        "category": "comercial",
        "label": "Alerta Planilha de Preços (Beta)",
        "icon": "🧪",
        "description": "Exibe banner de alerta de discrepâncias entre a Planilha de Preços e os canais com modal de diagnóstico (delegação exclusiva Jam/Fauzer)",
        "default_roles": ["super_admin"],
        "super_admin_only": True,
    },
    "outlet_header_v2": {
        "category": "comercial",
        "label": "Cabeçalho Compacto Outlet (Beta)",
        "icon": "🧪",
        "description": "Ativa o novo cabeçalho organizado do /admin/outlet com KPIs compactos, automação recolhível e painel focado em Nome da Promoção e Frases (delegação exclusiva Jam/Fauzer)",
        "default_roles": ["super_admin"],
        "super_admin_only": True,
    },
    "atacado_header_v2": {
        "category": "comercial",
        "label": "Cabeçalho Compacto Atacado (Beta)",
        "icon": "🧪",
        "description": "Ativa o novo cabeçalho organizado do /admin/atacado com KPIs compactos, planilha/sync em acordeon e painel focado em Campanha e Frases CNPJ (delegação exclusiva Jam/Fauzer)",
        "default_roles": ["super_admin"],
        "super_admin_only": True,
    },
    "showroom": {
        "category": "comercial",
        "label": "Modelos & Showroom",
        "icon": "📺",
        "description": "Gestão de modelos e painel de vitrine Modo TV",
        "default_roles": ["admin", "support", "sales"],
    },
    "workshop_schedule": {
        "category": "comercial",
        "label": "Agenda de Montagens (Beta)",
        "icon": "🔧",
        "description": "Agendamento e controle de montagens, revisões, entregas e cotas por funcionário (delegação exclusiva Jam/Fauzer)",
        "default_roles": ["super_admin"],
        "super_admin_only": True,
    },
    "workshop_photo_check": {
        "category": "comercial",
        "label": "Checklist por Foto Oficina (Beta)",
        "icon": "🧪",
        "description": "Libera o checklist fotográfico obrigatório (7 ângulos) e perfil Mecânico na oficina em modo de teste (delegação exclusiva Jam/Fauzer)",
        "default_roles": ["super_admin"],
        "super_admin_only": True,
    },
    "workshop_photo_view": {
        "category": "comercial",
        "label": "Checklist Oficina • Consulta (Beta)",
        "icon": "🧪",
        "description": "Permite visualizar fotos e status do checklist da oficina em modo somente consulta para equipe de vendas (delegação exclusiva Jam/Fauzer)",
        "default_roles": ["super_admin"],
        "super_admin_only": True,
    },
    "workshop_quota_moderation": {
        "category": "comercial",
        "label": "Moderação de Estouro de Cotas",
        "icon": "🚨",
        "description": "Exibe alerta vermelho global e painel de moderação de estouro de cota na Oficina (gerentes da Agenda)",
        "default_roles": ["admin", "support", "sales"],
    },
    "product_hub": {
        "category": "comercial",
        "label": "Central de Produtos Mestre",
        "icon": "📦",
        "description": "Hub central de produtos, fichas técnicas canônicas e redistribuição para canais",
        "default_roles": ["admin", "support", "stock"],
    },
    "channel_first_release_modal": {
        "category": "comercial",
        "label": "Configuração 1ª Liberação Canal (Beta)",
        "icon": "🧪",
        "description": "Exige configuração de preço, parcelamento e estoque ao liberar um produto pela 1ª vez no Varejo ou Atacado (delegação exclusiva Jam/Fauzer)",
        "default_roles": ["super_admin"],
        "super_admin_only": True,
    },
    "prospector": {
        "category": "comercial",
        "label": "Prospecção de Leads",
        "icon": "🎯",
        "description": "Máquina automatizada de descoberta e abordagem B2B",
        "default_roles": ["admin", "support", "sales"],
    },
    "radar": {
        "category": "comercial",
        "label": "Radar de Mercado",
        "icon": "🛰️",
        "description": "Disparos táticos de prospecção por cidade e gestão de lotes",
        "default_roles": ["admin", "support", "sales"],
    },
    "promo_thumb_automation": {
        "category": "comercial",
        "label": "Automação de Thumbs & Capas (Beta)",
        "icon": "🖼️",
        "description": "Agendador 24/7 e herança de capas promocionais do Showroom para Atacado e Outlet",
        "default_roles": ["super_admin"],
        "super_admin_only": True,
    },

    # ---------------- LOGÍSTICA & ESTOQUE (4) ----------------
    "stock": {
        "category": "logistica",
        "label": "Estoque & Chassis",
        "icon": "📦",
        "description": "Consulta e alocação de veículos disponíveis",
        "default_roles": ["admin", "support", "stock", "sales", "finance"],
    },
    "freight": {
        "category": "logistica",
        "label": "Cotador de Fretes & Expedição",
        "icon": "🚚",
        "description": "Simulação com regras de cubagem e transportadoras",
        "default_roles": ["admin", "support", "sales", "stock", "finance"],
    },
    "freight_retail_mode": {
        "category": "logistica",
        "label": "Frete: Varejo NF Cheia (Beta)",
        "icon": "🛍️",
        "description": "Libera o seletor Atacado (1/3) vs Varejo (NF Cheia) no cotador de fretes (delegação exclusiva Jam/Fauzer)",
        "default_roles": ["super_admin"],
        "super_admin_only": True,
    },
    "imports": {
        "category": "logistica",
        "label": "Importações China",
        "icon": "🚢",
        "description": "Processos aduaneiros, PI, CI, câmbio, despesas Brasil e navios",
        "default_roles": ["admin", "support"],
    },
    "products": {
        "category": "logistica",
        "label": "Catálogo de Produtos & Fichas",
        "icon": "📋",
        "description": "Tabela de preços, pesos cubados e especificações técnicas",
        "default_roles": ["admin", "support", "stock", "finance"],
    },

    # ---------------- FINANCEIRO & FISCAL (4) ----------------
    "chassis_sales": {
        "category": "financeiro",
        "label": "Baixa & Separação por Chassi",
        "icon": "🔑",
        "description": "Bipagem de chassi para baixa de NF-e de venda, transferências e separação de pedidos",
        "default_roles": ["admin", "support", "finance", "sales"],
    },
    "payments": {
        "category": "financeiro",
        "label": "Pagamentos & Quitações",
        "icon": "💳",
        "description": "Controle de liquidações financeiras e baixas",
        "default_roles": ["admin", "support", "finance"],
    },
    "fiscal": {
        "category": "financeiro",
        "label": "Precificação Fiscal",
        "icon": "⚖️",
        "description": "Simulador tributário, MVAs e créditos interestaduais",
        "default_roles": ["admin", "support", "finance"],
    },
    "mpay": {
        "category": "financeiro",
        "label": "M-Pay Comprovantes & Conciliação",
        "icon": "💵",
        "description": "Visualização, auditoria e conciliação de comprovantes de pagamento",
        "default_roles": ["admin", "support", "finance"],
    },

    # ---------------- GOVERNANÇA & EQUIPE (4) ----------------
    "document_center": {
        "category": "governanca",
        "label": "Central Unificada de Documentos",
        "icon": "📁",
        "description": "Repositório oficial de contratos, certidões e arquivos",
        "default_roles": ["admin", "support"],
    },
    "internal_demands_ai_routing": {
        "category": "governanca",
        "label": "Roteamento IA de Demandas (Beta)",
        "icon": "🧪",
        "description": "Detecta e direciona automaticamente demandas das respostas para Jam/Geysa ou Fauzer (delegação exclusiva Jam/Fauzer)",
        "default_roles": ["super_admin"],
        "super_admin_only": True,
    },
    "employee_quality_report": {
        "category": "governanca",
        "label": "Relatório de Qualidade & Psicologia Social (Beta)",
        "icon": "🧪",
        "description": "Libera o Relatório Individual de Qualidade da Informação, Escudo de Streak e Painel de Impacto (delegação exclusiva Jam/Fauzer)",
        "default_roles": ["super_admin"],
        "super_admin_only": True,
    },
    "reports_feedback_badge": {
        "category": "governanca",
        "label": "Quadro de Entregas: Marcação de Feedback (Beta)",
        "icon": "🧪",
        "description": "Exibe e permite alternar o selo de Feedback Enviado no Quadro de Entregas Semanais (delegação exclusiva Jam/Fauzer)",
        "default_roles": ["super_admin"],
        "super_admin_only": True,
    },
    "fauzer_exclusive_report": {
        "category": "governanca",
        "label": "Relatório Exclusivo Fauzer & Envio Gerência (Beta)",
        "icon": "🧪",
        "description": "Libera a aba exclusiva de preenchimento do Fauzer no Dossiê do Ciclo e envio direto à Gerência via WhatsApp (delegação exclusiva Jam/Fauzer)",
        "default_roles": ["super_admin"],
        "super_admin_only": True,
    },
    "alignment_demand_filters": {
        "category": "governanca",
        "label": "Filtros de Direcionamento & Relatório Objetivo (Beta)",
        "icon": "🧪",
        "description": "Filtra colaboradores por Demanda Jam/Geysa/Fauzer/Registrado e gera relatório ultra-objetivo por ciclo (delegação exclusiva Jam/Fauzer)",
        "default_roles": ["super_admin"],
        "super_admin_only": True,
    },
    "implementation_plan": {
        "category": "governanca",
        "label": "Gestão Interna & Governança",
        "icon": "📊",
        "description": "Painel executivo da diretoria, relatórios semanais e governança MAJ",
        "default_roles": ["admin", "support"],
    },
    "users": {
        "category": "governanca",
        "label": "Gestão de Usuários & Senhas",
        "icon": "🔐",
        "description": "Cadastro de equipe e controle de acessos individuais",
        "default_roles": ["admin"],
    },
    "users_lgpd_offboarding": {
        "category": "governanca",
        "label": "Desligamento LGPD (Beta)",
        "icon": "🧪",
        "description": "Libera o fluxo assistido de desligamento, PII Scan e Relatório Situacional LGPD em modo de teste (delegação exclusiva Jam/Fauzer)",
        "default_roles": ["super_admin"],
        "super_admin_only": True,
    },
    "audit_logs": {
        "category": "governanca",
        "label": "Trilha de Auditoria",
        "icon": "🛡️",
        "description": "Rastreamento forense de ações e segurança do sistema",
        "default_roles": ["admin", "support"],
    },
    "support_tickets": {
        "category": "governanca",
        "label": "Central de Suporte & Chamados",
        "icon": "🛠️",
        "description": "Gestão de chamados, suporte a erros, pedidos de alteração e atendimento",
        "default_roles": ["admin", "support"],
    },
    "support_sidebar_sectors": {
        "category": "governanca",
        "label": "Suporte: Seletor Estilo Sidebar (Beta)",
        "icon": "🧪",
        "description": "Libera o seletor de setores organizado por categorias da Sidebar no Suporte (delegação exclusiva Jam/Fauzer)",
        "default_roles": ["super_admin"],
        "super_admin_only": True,
    },

    # ---------------- INTEGRAÇÕES & SISTEMA (5) ----------------
    "data_sources": {
        "category": "integracoes",
        "label": "Fontes de Dados (24/7)",
        "icon": "⚡",
        "description": "Mapeamento de planilhas e motores contínuos de sincronização",
        "default_roles": ["admin", "support"],
    },
    "connections": {
        "category": "integracoes",
        "label": "Central de Conexões & APIs",
        "icon": "🔌",
        "description": "Gerenciamento de chaves e webhooks de serviços externos",
        "default_roles": ["admin", "support"],
    },
    "bling": {
        "category": "integracoes",
        "label": "Integração Bling ERP",
        "icon": "🔄",
        "description": "Sincronização de pedidos de venda e notas fiscais",
        "default_roles": ["admin", "support"],
    },
    "backups": {
        "category": "integracoes",
        "label": "Backups Físicos & Snapshots",
        "icon": "💾",
        "description": "Download e auditoria de cópias de segurança do banco",
        "default_roles": ["admin", "support"],
    },
    "infra": {
        "category": "integracoes",
        "label": "Monitor de Infra & Vercel",
        "icon": "📡",
        "description": "Telemetria de logs, tempo de resposta e integridade da nuvem",
        "default_roles": ["admin", "support"],
    },
    "infra_telemetry_live": {
        "category": "integracoes",
        "label": "Telemetria Render em Tempo Real (Beta)",
        "icon": "🧪",
        "description": "Libera telemetria viva de RAM, concorrência e latência do Render no painel e banner (delegação exclusiva Jam/Fauzer)",
        "default_roles": ["super_admin"],
        "super_admin_only": True,
    },
}


def parse_custom_permissions(raw: Any) -> Dict[str, bool]:
    """Converte formato do banco (string json ou dict) em dicionário padronizado."""
    if not raw:
        return {}
    if isinstance(raw, dict):
        return {str(k): bool(v) for k, v in raw.items()}
    if isinstance(raw, str):
        try:
            d = json.loads(raw)
            return {str(k): bool(v) for k, v in d.items()} if isinstance(d, dict) else {}
        except Exception:
            return {}
    return {}


def get_default_permission_for_role(role: str, perm_key: str) -> bool:
    """Verifica se a permissão é concedida por padrão para o cargo especificado."""
    meta = ALL_PERMISSIONS.get(perm_key)
    if not meta:
        return False
    return role in meta.get("default_roles", [])


def user_has_permission_check(u: Optional[Dict[str, Any]], permission_key: str, default_for_sales: bool = False) -> bool:
    """
    Avalia se o usuário tem permissão para acessar determinado módulo.
    Regra acordada:
    1. Fundadores mestre (@jam e @fauzer) têm acesso 100% irrestrito sempre.
    2. Se a permissão estiver explicitamente gravada em 'custom_permissions', ela SOBREPÕE
       qualquer cargo (mesmo Diretoria/admin ou Vendas).
    3. Se não estiver configurada no custom_permissions, assume o padrão natural do cargo.
    """
    if not u:
        return False

    username = str(u.get("username", "")).strip().lower()
    if username in SUPER_ADMINS:
        return True

    perms = parse_custom_permissions(u.get("custom_permissions"))

    # Sobreposição explícita tem prioridade máxima
    if permission_key in perms:
        return bool(perms[permission_key])

    # Se não foi personalizada, assume o padrão do cargo
    role = str(u.get("role", "sales")).strip().lower()
    return get_default_permission_for_role(role, permission_key)


def get_user_effective_permissions(u: Dict[str, Any]) -> Dict[str, bool]:
    """Retorna o estado efetivo (True/False) de todas as 22 permissões para um usuário."""
    res: Dict[str, bool] = {}
    for perm_key in ALL_PERMISSIONS:
        res[perm_key] = user_has_permission_check(u, perm_key)
    return res


def get_role_preset(role: str) -> Dict[str, bool]:
    """Gera o mapa padrão de permissões ativas para um determinado cargo."""
    preset: Dict[str, bool] = {}
    for perm_key, meta in ALL_PERMISSIONS.items():
        preset[perm_key] = (role in meta.get("default_roles", []))
    return preset

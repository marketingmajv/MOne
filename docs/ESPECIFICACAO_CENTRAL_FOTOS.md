# Especificação Técnica — Centralização de Fotos na Central de Produtos (M-One)

- **Módulo:** Central de Produtos Mestre (`/admin/central-produtos`) + Canais Comerciais (`Outlet`, `Atacado`, `Showroom`)
- **Estratégia de Liberação:** 🧪 **Beta Restrito** (`super_admin_only: True`, chave sugerida: `centralized_media`, visível para `@jam` e `@fauzer` e delegável em `/users`)
- **Status:** Escopo aprovado no `/grill-me`, aguardando implementação controlada.

---

## 1. Problema Atual
Hoje cada canal comercial (`Outlet MAJ`, `MAJ Atacado CNPJ`, `Showroom / Modelos`) possui seu próprio formulário/rotina de upload de imagens (`routes/outlet_routes.py`, `routes/atacado_routes.py`, `routes/showroom_routes.py`).
Além disso, em [product_hub_propagation.py](file:///Users/macstudio-maj/Documents/Desenvolvimento/Aplicativos/MOne/services/product_hub_propagation.py#L84-L128), ao atualizar produtos já existentes no Outlet e no Atacado, a propagação atualiza `image_main`, mas **não propaga `images_gallery`**.

Isso gera retrabalho de upload da mesma foto em 3 lugares diferentes e risco de divergência visual entre canais.

---

## 2. Decisões Aprovadas no Escopo (`/grill-me`)

1. **Lançamento em 🧪 Beta Restrito**:
   - Registrar a permissão `"centralized_media"` em [user_permission_service.py](file:///Users/macstudio-maj/Documents/Desenvolvimento/Aplicativos/MOne/services/user_permission_service.py) com `"super_admin_only": True` e `"default_roles": ["super_admin"]`.
2. **Fonte Única + Atalho nos Canais**:
   - A **Central de Produtos** (`/admin/central-produtos`) passa a ser a fonte única de verdade para **Foto Principal (`image_main`)** e **Galeria (`images_gallery`)**.
   - Nos painéis de **Outlet**, **Atacado** e **Showroom** (para usuários com a flag Beta ativa), os modais de edição exibem a **prévia somente-leitura das fotos herdadas** + botão direto **`📸 Gerenciar Fotos na Central`** (`/admin/central-produtos?q=<nome>`), removendo uploads duplicados por canal.
3. **Migração Automática (Backfill Seguro)**:
   - Antes de consolidar, executar rotina idempotente de backfill que percorre `master_products` e, para qualquer produto sem `image_main` ou `images_gallery` completos, **importa automaticamente** as fotos e galerias existentes em `outlet_items`, `atacado_items` e `showroom_models` (sem sobrescrever o que já estiver preenchido na Central).

---

## 3. Arquitetura e Arquivos-Alvo

### 3.1. Backfill & Propagação (`services/product_hub_propagation.py` e `services/product_media_backfill.py`)
- **[NEW] `services/product_media_backfill.py`** (< 250 linhas):
  - `backfill_channel_media_to_hub()`: consolida fotos existentes de `outlet_items`, `atacado_items` e `showroom_models` para `master_products` (deduplicando URLs e preservando `image_main` existente).
- **[MODIFY] `services/product_hub_propagation.py`**:
  - Nos `UPDATE` de `outlet_items`, `atacado_items` e `showroom_models`, propagar **sempre** `image_main` **e** `images_gallery` (quando presentes na Central), mantendo a **Regra Anti-Reset** (se a Central ainda estiver vazia, não apagar fotos existentes no canal).

### 3.2. RBAC & Feature Flag (`services/user_permission_service.py` e `scripts/permissions_audit.py`)
- Registrar `"centralized_media"` em `ALL_PERMISSIONS` (`category: "comercial"`, `super_admin_only: True`).

### 3.3. Interface da Central & Canais
- **[MODIFY] `templates/admin/product_hub.html`**:
  - Garantir que o modal da Central exiba claramente capa + galeria ordenável/removível e botão de propagação imediata para os canais.
- **[MODIFY] `templates/outlet/admin.html`, `templates/atacado/admin.html`, `templates/showroom/admin_models.html` (e parciais)**:
  - Quando `user_has_permission(me, 'centralized_media')` for `True`: substituir inputs de upload local pela prévia herdada + link **`📸 Gerenciar Fotos na Central`**.
  - Quando `False`: manter comportamento legado intacto até a promoção para Produção Geral.

---

## 4. Critérios de Validação
1. Executar rotina de backfill em modo dry-run e depois real, confirmando zero perda de fotos atuais no Outlet, Atacado e Showroom.
2. Subir foto principal + 3 fotos na galeria de um produto na Central de Produtos e clicar em propagar ➔ confirmar atualização imediata em `/outlet`, `/atacado` e `/show-room`.
3. Rodar `scripts/monolith_watcher.py --scan`, `scripts/permissions_audit.py`, `scripts/ux_audit.py` e `scripts/validate.py` sem erros.

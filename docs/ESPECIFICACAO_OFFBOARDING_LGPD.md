# Especificação Técnica — Sistema de Desligamento & Compliance LGPD de Colaboradores (M-One)

**Data:** 11/12/2026  
**Estratégia de Liberação:** `🧪 Beta Restrito` (`super_admin_only: True` — exclusivo `@jam` e `@fauzer`, delegável em `/users`)  
**Base Legal:** Lei Geral de Proteção de Dados (Lei nº 13.709/2018 — Arts. 5º, 6º, 12, 15 e 16) e orientações da ANPD.

---

## 1. Objetivo
Substituir a exclusão destrutiva atual (`/users/<uid>/delete`, que apenas anula `created_by` e apaga o registro em `users`) por um **Fluxo Assistido de Offboarding LGPD** que:
1. Bloqueia imediatamente o acesso do colaborador e revoga permissões.
2. Transfere ativos operacionais em aberto (agendamentos da oficina e linhas de WhatsApp monitoradas) para um colaborador destino.
3. Executa uma **varredura completa de dados pessoais residuais (PII Scan)** — relacional e textual.
4. Aplica a **Matriz Híbrida LGPD** (Eliminação × Anonimização Seletiva × Retenção Legal Art. 16).
5. Gera, persiste e permite exportar o **Relatório Situacional de Desligamento** (PDF/Impressão + JSON).

---

## 2. Arquitetura Modular (Anti-Monólito `< 500` linhas/arquivo)

| Camada | Arquivo | Responsabilidade |
| :--- | :--- | :--- |
| **Serviço Principal** | `services/lgpd_offboarding_service.py` | Schema `lgpd_offboarding_reports`, PII Scan (relacional + textual), transferência de ativos, execução transacional do desligamento e exportação JSON. |
| **Rotas** | `routes/lgpd_offboarding_routes.py` | Endpoints `/api/users/<uid>/offboarding/preview`, `/api/users/<uid>/offboarding/execute`, `/api/users/offboarding/history`, `/api/users/offboarding/<report_id>` (protegidos por `user_has_permission(me, "users_lgpd_offboarding")`). |
| **RBAC** | `services/user_permission_service.py` + `scripts/permissions_audit.py` | Chave `users_lgpd_offboarding` com `"default_roles": ["super_admin"]`, `"super_admin_only": True`, categoria `governanca`. |
| **Frontend JS** | `static/js/lgpd-offboarding.js` | Controlador Alpine.js do wizard de desligamento (pré-scan, seleção de destino, confirmação, modal do Relatório Situacional, histórico e impressão/PDF). |
| **UI / Modais** | `templates/lgpd_offboarding_modals.html` (incluído em `templates/users.html`) | Modais com `<template x-teleport="body">`, `.modal-close-btn` com SVG geométrico e tema Dark First. |

---

## 3. Modelo de Dados (`lgpd_offboarding_reports`)
```sql
CREATE TABLE IF NOT EXISTS lgpd_offboarding_reports (
    id SERIAL PRIMARY KEY,
    target_user_id INTEGER NOT NULL,
    target_username_hash VARCHAR(64) NOT NULL,
    target_role VARCHAR(50),
    reason VARCHAR(120) DEFAULT 'Desligamento',
    transfer_to_user_id INTEGER,
    executed_by_user_id INTEGER NOT NULL,
    executed_by_username VARCHAR(80) NOT NULL,
    executed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    summary_json TEXT NOT NULL,
    pii_scan_json TEXT NOT NULL
);
```

---

## 4. Matriz de Destinação de Dados (Híbrido LGPD)

### A. Bloqueio & Revogação Imediata
- `users.active = FALSE`
- `users.password_hash` rotacionado para hash aleatório irrecuperável
- `users.custom_permissions = '{}'`
- Remoção de `workshop_access_rules` (`username`) e inativação em `workshop_employees` (`is_active = FALSE` onde `user_id = uid`)

### B. Eliminação de PII Acessória (Art. 15)
- `users.phone = NULL`
- Remoção em `support_preferences` (`user_id = uid`)
- Remoção em `maj_employee_doc_links` (`employee_key = username`)

### C. Transferência de Ativos Operacionais
- `workshop_schedules` com `status IN ('agendada', 'em_montagem')` e `seller_username = username`:
  - Se `transfer_to_user_id` informado: atualiza `seller_username` e `seller_name` para o colaborador destino.
  - Se não informado: mantém vínculo histórico ou marca como sem responsável conforme seleção.
- `whatsapp_monitored_lines` onde `assigned_user_id = uid`: transfere para `transfer_to_user_id` (ou `NULL`).

### D. Anonimização Seletiva (Art. 5º, XI e Art. 12)
- Em `users`: `name = 'Colaborador Desligado #' || id`, `username = 'desligado_' || id || '_' || substr(hash, 1, 6)`.
- Em tabelas não-fiscais sem obrigação legal de identificação nominal direta (`whatsapp_messages.seller_name`, `stock_audits.started_by_name`), substituir pelo identificador anonimizado quando aplicável.

### E. Retenção Legal Obrigatória (Art. 16, I e IV)
Mantidos íntegros com base legal documentada no relatório:
- `sales`, `imports`, `payments`, `fiscal_batches`, `fiscal_simulations`, `freight_quotes`, `mpay_transactions` *(obrigação fiscal/tributária — mín. 5 anos)*.
- `maj_employee_reports` *(histórico corporativo/trabalhista — mín. 2 a 5 anos)*.
- `audit_log`, `mpay_audit_logs` *(segurança da informação e rastreabilidade — Art. 16)*.

---

## 5. Varredura Completa de PII Residual (PII Scan)
Antes e depois da execução, o serviço deve varrer:
1. **Vínculos relacionais por `user_id` / `username` / `employee_key`** em todas as 17 tabelas mapeadas.
2. **Menções em texto livre** (`ILIKE` / `LIKE` por telefone pessoal original, nome completo e `@username`) em:
   - `workshop_schedules.notes`
   - `audit_log.detail`
   - `maj_employee_reports.answers_json`
   - `payments.description`
   - `imports.notes`
3. O resultado detalhado (tabela, quantidade de ocorrências, status: `Eliminado`, `Anonimizado`, `Transferido`, `Retido Art. 16` ou `Menção Residual`) compõe o `pii_scan_json` do Relatório Situacional.

---

## 6. Relatório Situacional de Desligamento & UI
- **Em `/users`**:
  - Botão `🛡️ Desligar (LGPD)` visível apenas se `can_lgpd_offboarding` (e badge `🧪 Beta Restrito` + link de delegação).
  - Aba/botão `📋 Histórico LGPD` listando todos os relatórios gerados em `lgpd_offboarding_reports`.
- **Modal do Relatório Situacional**:
  - Identificação do evento (ID/hash, cargo, motivo, executor, data/hora).
  - Resumo de acessos revogados e transferências realizadas.
  - Matriz LGPD (Eliminado × Anonimizado × Retido Art. 16) + achados do PII Scan em texto livre.
  - Ações: **`🖨️ Imprimir / Salvar PDF`** (`window.print()`) e **`⬇️ Baixar JSON`**.

---

## 7. Checklist de Validação Pós-Implementação
- `.venv/bin/python3 scripts/monolith_watcher.py --scan`
- `.venv/bin/python3 scripts/permissions_audit.py`
- `.venv/bin/python3 scripts/ux_audit.py`
- `.venv/bin/python3 scripts/client_syntax_audit.py`
- `.venv/bin/python3 scripts/validate.py`

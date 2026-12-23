# Especificação: Filtros de Direcionamento & Relatório Objetivo de Demandas

## 1. Objetivo
Transformar os 4 marcadores do modal de avaliação (`✓ Registrado pela Gerência`, `👔 Demanda Jam`, `💼 Demanda Geysa`, `⚡ Demanda Fauzer`) em **filtros operacionais com contadores** na tela do ciclo (`/admin/plano/ciclo/<id>`), acompanhados de um **gerador de relatório ultra-objetivo para WhatsApp**.

## 2. Governança (`beta_feature_flag`)
- **Permissão**: `alignment_demand_filters` (`super_admin_only: True`, `default_roles: ["super_admin"]`) em `services/user_permission_service.py`.
- Visível inicialmente para `@jam` e `@fauzer`, delegável em `/users`.

## 3. Regras Funcionais
1. **Barra de Filtros com Contadores**:
   - `Todos`
   - `✓ Registrado pela Gerência (N)`
   - `👔 Demanda Jam (N)`
   - `💼 Demanda Geysa (N)`
   - `⚡ Demanda Fauzer (N)`
2. **Filtragem da Tabela**:
   - Ao selecionar uma tag, exibe apenas os colaboradores que possuem marcações daquela tag no ciclo.
3. **Relatório Ultra-Objetivo (WhatsApp)**:
   - Consolida todas as marcações da tag selecionada no formato direto:
     `• *<Colaborador>* (<Pergunta>): <Texto escrito na caixa da demanda>`
   - Sem o texto longo da resposta original do colaborador.
   - Caixa de texto editável e botão `✅ Copiar Relatório Objetivo`.

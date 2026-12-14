# Especificação Técnica — Checklist por Foto da Oficina & Perfil Mecânico (M-One)

**Data:** 14/12/2026  
**Estratégia de Liberação:** `🧪 Beta Restrito` (`workshop_photo_check` com `super_admin_only: True` — exclusivo `@jam` e `@fauzer`, delegável em `/users`)  
**Origem:** Demanda do Ricardo (vídeo explicativo no Modo TV/Tablet da oficina) + Pasta de Referência no Drive (`PARAMETROS PARA CHECK`).

---

## 1. Objetivo
Implementar o **Checklist Fotográfico Obrigatório (7 ângulos)** para montagens e recebimento de manutenções na oficina, com:
1. Novo nível de acesso **`Mecânico / Oficina` (`mechanic`)** na Agenda de Montagens, com visão focada em tablet/monitor (cards estilo Modo TV + lista de Montagem e Manutenção), **bloqueado contra qualquer alteração** nos dados do pedido/agendamento.
2. Envio das **7 fotos obrigatórias** no próprio agendamento, exibindo mini fotos-guia copiadas da pasta de referência do Google Drive.
3. **Trava de conclusão (7/7)**: mecânicos e vendedores só podem concluir o check quando todas as 7 fotos estiverem enviadas; apenas a Gerência (`manager`) pode concluir manualmente em casos excepcionais com aviso.
4. **Recebimento de Manutenção para Vendedores**: qualquer vendedor vê o botão `📸 Check / Fotos` nos pedidos de **Manutenção** para anexar as 7 fotos na chegada do veículo, sem poder editar os campos do agendamento.

---

## 2. As 7 Fotos Obrigatórias & Origem das Imagens-Guia
Pasta de referência no Google Drive:
`/Users/macstudio-maj/Library/CloudStorage/GoogleDrive-marketingmajv@gmail.com/Meu Drive/M-ONE/AGENDAMENTO E MONTAGEM/PARAMETROS PARA CHECK`

Copiar (convertendo/otimizando para `.jpeg`/`.webp`) para `static/img/workshop-check-ref/` (e sincronizar `api/static/img/workshop-check-ref/`):

| Slot (`photo_slot`) | Rótulo na Interface | Arquivo de Referência (Drive) |
| :--- | :--- | :--- |
| `front` | **1. Frente** | `CHECK FRONTAL.jpeg` |
| `right_side` | **2. Lateral Direita** | `CHECK LATERAL DIRETA.jpeg` |
| `left_side` | **3. Lateral Esquerda** | `CHECK LATERAL ESQUERDA.jpeg` |
| `rear` | **4. Traseira** | `CHECK TRASEIRO.jpeg` |
| `dashboard_on` | **5. Painel Ligado** | `CHECK DE PAINEL.jpeg` |
| `charger` | **6. Carregador** | `CHECK GARREGADOR DO VEICULO.jpeg` |
| `manual_checklist` | **7. Checklist Manual** | `CHECK LIST.jpeg` |

---

## 3. Arquitetura Modular (Anti-Monólito `< 500` linhas/arquivo)

| Camada | Arquivo | Responsabilidade |
| :--- | :--- | :--- |
| **Serviço de Fotos** | `services/workshop_photo_check_service.py` | Schema `workshop_schedule_photos`, upload seguro (`upload_security_service` + `media_storage_service`), resumo `X/7` por agendamento, verificação de conclusão `7/7` e validação do nível `mechanic`. |
| **Rotas** | `routes/workshop_photo_routes.py` (registrado em `routes/__init__.py`) | `GET /api/agenda-montagens/<id>/photos`, `POST /api/agenda-montagens/<id>/photos/<slot>`, `DELETE /api/agenda-montagens/<id>/photos/<slot>`, `POST /api/agenda-montagens/<id>/complete-check`. |
| **Nível Mecânico** | `services/workshop_access_service.py` & `services/workshop_schedule_service.py` | Incluir `"mechanic"` em `VALID_WORKSHOP_LEVELS` (`manager`, `seller`, `mechanic`, `viewer`). Bloquear `create_schedule`, `update_schedule` e `delete_schedule` para `mechanic` (somente leitura nos pedidos; só pode enviar fotos e concluir check com 7/7). |
| **RBAC Beta** | `services/user_permission_service.py` & `scripts/permissions_audit.py` | Chave `workshop_photo_check` com `"default_roles": ["super_admin"]`, `"super_admin_only": True`, categoria `logistica`. |
| **Frontend JS** | `static/js/workshop-photo-check.js` | Controlador Alpine.js do modal de Checklist por Foto (7 slots com foto-guia clicável, preview/substituição, barra `X/7`, botão `✅ Concluir Check` bloqueado até `7/7`). |
| **UI / Modais** | `templates/workshop_photo_check_modal.html` + `templates/workshop_schedule.html` | Modal com `<template x-teleport="body">`, `.modal-close-btn` com SVG geométrico, indicador clicável `📸 X/7` na tabela/cards e visão tablet para `mechanic` (clique no card abre o checklist). |

---

## 4. Modelo de Dados (`workshop_schedule_photos`)
```sql
CREATE TABLE IF NOT EXISTS workshop_schedule_photos (
    id SERIAL PRIMARY KEY,
    schedule_id INTEGER NOT NULL,
    photo_slot VARCHAR(40) NOT NULL,
    image_url TEXT NOT NULL,
    uploaded_by_username VARCHAR(80) NOT NULL,
    uploaded_by_name VARCHAR(120),
    uploaded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(schedule_id, photo_slot)
);
```

---

## 5. Regras de Negócio & Segurança
1. **Imutabilidade dos Pedidos (`mechanic` e `seller` no check)**:
   - `mechanic` não cria, não edita e não exclui agendamentos (`403 Forbidden` no backend).
   - `seller` continua não podendo editar pedidos de outros vendedores, mas em pedidos de `manutencao` (com `can_photo_check = True`) pode anexar/visualizar as 7 fotos de recebimento sem alterar campos do pedido.
2. **Trava de Conclusão (`7/7`)**:
   - Em `update_schedule` (quando `status == "concluida"`) e `complete-check`: se `can_photo_check` estiver ativo para o fluxo e `uploaded_count < 7`:
     - `mechanic` e `seller`: **bloqueado** (`400`: *"Envie todas as 7 fotos obrigatórias antes de concluir (X/7)."*).
     - `manager`: permitido apenas mediante confirmação explícita (`force_without_photos: true`) com registro no `audit_log`.
3. **Upload Seguro**:
   - Validar via `validate_file_storage(file, {"image"}, max_mb=15)` (`services/upload_security_service.py`), otimizar em WebP (`optimize_uploaded_file`) e persistir no PostgreSQL via `save_media_bytes` (`services/media_storage_service.py`).

---

## 6. Checklist de Validação Pós-Implementação
- `.venv/bin/python3 scripts/monolith_watcher.py --scan`
- `.venv/bin/python3 scripts/permissions_audit.py`
- `.venv/bin/python3 scripts/ux_audit.py`
- `.venv/bin/python3 scripts/client_syntax_audit.py`
- `.venv/bin/python3 scripts/validate.py`

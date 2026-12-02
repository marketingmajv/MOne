# Especificação Técnica — Campanha Dezembro Májico (`/outlet`) — Opção 1B

**Status:** Aprovado para implementação futura (`Liberação Geral Imediata`)  
**Opção Escolhida:** **Opção 1B — Hero Centralizado + Bolas de Natal Sutis**  
**Referência Visual:** [mockup_opcao1_natal.png](file:///Users/macstudio-maj/.gemini/antigravity/brain/ce7b8aa9-ca9a-45a8-a7e5-f37b3856d4a2/mockup_opcao1_natal.png)  
**Asset Pronto (Fundo Transparente):** `public/images/campaigns/dezembro-majico-logo.webp`

---

## 1. Objetivo
Substituir o tema visual de **Black November** no catálogo público do Outlet (`/outlet`, `templates/outlet/catalog.html`) pela campanha oficial de **Dezembro Májico**, utilizando o selo 3D oficial com fundo transparente e ornamentos natalinos sutis nas laterais do Hero, mantendo o catálogo de veículos visível acima da dobra (*above the fold*).

---

## 2. Escopo Visual e Técnico (Opção 1B)

1. **Faixa Superior (Marquee)**:
   - Substituir a faixa laranja atual de Black November por degradê verde esmeralda ➔ dourado (`linear-gradient(90deg, #059669, #b45309)` ou `#059669` ➔ `#d97706`) com texto atualizado de Dezembro Májico.
2. **Hero Centralizado com Logo Transparente**:
   - Substituir a pílula `QUEIMA DE ESTOQUE OFICIAL MAJ` e o `<h1>BLACK NOVEMBER – MAJ MOBILIDADE</h1>` pelo logo `/public/images/campaigns/dezembro-majico-logo.webp` centralizado (`max-height: 210px` no desktop, `145px` no mobile).
   - Aplicar brilho radial suave atrás do logo (`radial-gradient(ellipse, rgba(0, 229, 153, 0.16), rgba(229, 169, 59, 0.10), transparent 70%)`) para integração natural com o fundo `#0a0f1c`.
   - Subtítulo limpo abaixo do logo: *"Queima de Estoque Oficial • Veículos Elétricos com Condições Especiais de Dezembro"*.
   - Manter os 4 cards de KPI (`15+`, `18X`, `Até 20%`, `100%`) logo abaixo.
3. **Bolas de Natal Sutis nas Laterais do Hero**:
   - Adicionar ornamentos SVG/CSS leves nas laterais esquerda e direita do Hero (cores vermelho rubi, dourado e verde esmeralda com fios dourados finos de `1px`, baixa opacidade/brilho suave e `pointer-events: none`), ocultos ou reduzidos em telas mobile estreitas (`< 640px`) para não sobrepor o logo.
4. **Arquivos-Alvo**:
   - `public/images/campaigns/dezembro-majico-logo.webp` (já gerado e pronto)
   - `templates/outlet/catalog.html` (e espelho `api/templates/outlet/catalog.html` sincronizado via `scripts/validate.py`)
   - Opcional: atualizar `outlet_settings` padrão se o texto do Hero/marquee vier do banco (`outlet_title` / `outlet_urgency_text`).

---

## 3. Critérios de Aceite e Validações
- Logo sem caixa/borda preta sobre o fundo `#0a0f1c`.
- Catálogo de produtos visível acima da dobra em desktop (`1280x720`) e responsivo no mobile.
- Executar `scripts/ux_audit.py`, `scripts/monolith_watcher.py --scan` e `scripts/validate.py` antes do deploy.

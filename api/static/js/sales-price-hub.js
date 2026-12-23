/**
 * M-One Sales Price Hub (static/js/sales-price-hub.js)
 * Painel de consulta comercial (somente leitura) para vendedores:
 * - Tabs: Atacado B2B, Varejo B2C e Comparador Lado a Lado
 * - Simulador rápido de proposta + Copiar Oferta WhatsApp
 * - Integração com gráfico de histórico de preços (MOnePriceHistory)
 */
function salesPriceHub() {
  const raw = window.SALES_PRICE_HUB_DATA || { atacado: [], outlet: [], comparison: [], categories: [] };
  return {
    tab: 'outlet',
    search: '',
    category: 'all',
    onlyInStock: false,
    atacado: raw.atacado || [],
    outlet: raw.outlet || [],
    comparison: raw.comparison || [],
    categories: raw.categories || [],

    isDetailOpen: false,
    activeChannel: 'atacado',
    selectedItem: null,

    // Simulador
    simQty: 3,
    simPayment: 'pix', // 'pix' | '12x' | '18x'
    simAssembly: false,
    waPreviewOpen: false,
    waPreviewText: '',
    copiedToast: false,

    fmtBRL(v) {
      const n = Number(v || 0);
      if (!Number.isFinite(n) || n <= 0) return 'Sob consulta';
      return n.toLocaleString('pt-BR', { style: 'currency', currency: 'BRL' });
    },

    trendLabel(pct) {
      const n = Number(pct || 0);
      if (n > 0.05) return `📈 +${n.toFixed(1)}%`;
      if (n < -0.05) return `📉 ${n.toFixed(1)}%`;
      return '➖ Estável';
    },

    trendStyle(pct) {
      const n = Number(pct || 0);
      if (n > 0.05) return 'background:#fef3c7;color:#92400e;border:1px solid #f59e0b;display:inline-block;';
      if (n < -0.05) return 'background:#d1fae5;color:#065f46;border:1px solid #10b981;display:inline-block;';
      return 'background:#e2e8f0;color:#334155;border:1px solid #94a3b8;display:inline-block;';
    },

    _matchesFilter(item) {
      const q = (this.search || '').trim().toLowerCase();
      if (q && !(item.name || '').toLowerCase().includes(q) && !(item.color || '').toLowerCase().includes(q)) {
        return false;
      }
      if (this.category !== 'all' && (item.category || '') !== this.category) {
        return false;
      }
      if (this.onlyInStock && Number(item.stock_qty || 0) <= 0) {
        return false;
      }
      return true;
    },

    get filteredAtacado() {
      return this.atacado.filter((i) => this._matchesFilter(i));
    },

    get filteredOutlet() {
      return this.outlet.filter((i) => this._matchesFilter(i));
    },

    get filteredComparison() {
      const q = (this.search || '').trim().toLowerCase();
      return this.comparison.filter((row) => {
        if (q && !(row.name || '').toLowerCase().includes(q)) return false;
        if (this.category !== 'all' && (row.category || '') !== this.category) return false;
        if (this.onlyInStock) {
          const stkA = row.atacado ? Number(row.atacado.stock_qty || 0) : 0;
          const stkO = row.outlet ? Number(row.outlet.stock_qty || 0) : 0;
          if (stkA <= 0 && stkO <= 0) return false;
        }
        return true;
      });
    },

    _normKey(name) {
      return (name || '').toUpperCase().replace(/MAJ/g, '').replace(/[^A-Z0-9]/g, '');
    },

    findItemInChannel(name, targetChannel) {
      const key = this._normKey(name);
      const list = targetChannel === 'atacado' ? this.atacado : this.outlet;
      return list.find((it) => this._normKey(it.name) === key) || null;
    },

    canSwitchChannel(targetChannel) {
      if (!this.selectedItem) return false;
      if (this.activeChannel === targetChannel) return true;
      return !!this.findItemInChannel(this.selectedItem.name, targetChannel);
    },

    switchDetailChannel(targetChannel) {
      if (!this.selectedItem || this.activeChannel === targetChannel) return;
      const matched = this.findItemInChannel(this.selectedItem.name, targetChannel);
      if (!matched) return;
      this.selectedItem = matched;
      this.activeChannel = targetChannel;
      this.simQty = targetChannel === 'atacado' ? 3 : 1;
      this.simPayment = 'pix';
      this.simAssembly = false;
      this.waPreviewOpen = false;
      this.waPreviewText = '';
      this.copiedToast = false;
      setTimeout(() => {
        if (window.MOnePriceHistory) {
          window.MOnePriceHistory.load(targetChannel, matched.id, 'all');
        }
      }, 40);
    },

    openDetails(item, channel) {
      if (!item) return;
      this.selectedItem = item;
      this.activeChannel = channel || item.channel || 'atacado';
      this.simQty = this.activeChannel === 'atacado' ? 3 : 1;
      this.simPayment = 'pix';
      this.simAssembly = false;
      this.waPreviewOpen = false;
      this.waPreviewText = '';
      this.copiedToast = false;
      this.isDetailOpen = true;
      setTimeout(() => {
        if (window.MOnePriceHistory) {
          window.MOnePriceHistory.load(this.activeChannel, item.id, 'all');
        }
      }, 60);
    },

    closeDetails() {
      this.isDetailOpen = false;
    },

    get simUnitPrice() {
      if (!this.selectedItem) return 0;
      const qty = Math.max(1, parseInt(this.simQty || 1, 10));
      if (this.activeChannel === 'atacado') {
        if (qty >= 21) return Number(this.selectedItem.price_tier_3 || this.selectedItem.price_outlet || 0);
        if (qty >= 11) return Number(this.selectedItem.price_tier_2 || this.selectedItem.price_outlet || 0);
        return Number(this.selectedItem.price_outlet || 0);
      }
      const fee = (this.selectedItem.assembly_optional && this.simAssembly) ? Number(this.selectedItem.assembly_fee || 300) : 0;
      return Number(this.selectedItem.price_outlet || 0) + fee;
    },

    get simTierLabel() {
      const qty = Math.max(1, parseInt(this.simQty || 1, 10));
      if (qty >= 21) return 'Faixa 21+ un (-R$ 200/un)';
      if (qty >= 11) return 'Faixa 11 a 20 un (-R$ 100/un)';
      return 'Faixa Até 10 un (Base)';
    },

    get simTotalText() {
      if (!this.selectedItem) return '—';
      const qty = Math.max(1, parseInt(this.simQty || 1, 10));
      if (this.activeChannel === 'atacado') {
        return this.fmtBRL(this.simUnitPrice * qty);
      }
      if (this.simPayment === '12x') {
        const p12 = Number(this.selectedItem.installment_12 || 0);
        const feeParc = (this.selectedItem.assembly_optional && this.simAssembly) ? Number(this.selectedItem.assembly_fee || 300) / 12 : 0;
        return p12 > 0 ? `12x de ${this.fmtBRL(p12 + feeParc)}` : this.fmtBRL(this.simUnitPrice);
      }
      if (this.simPayment === '18x') {
        const p18 = Number(this.selectedItem.installment_18 || 0);
        const feeParc = (this.selectedItem.assembly_optional && this.simAssembly) ? Number(this.selectedItem.assembly_fee || 300) / 18 : 0;
        return p18 > 0 ? `18x de ${this.fmtBRL(p18 + feeParc)}` : this.fmtBRL(this.simUnitPrice);
      }
      return this.fmtBRL(this.simUnitPrice * qty);
    },

    buildWhatsAppOffer() {
      if (!this.selectedItem) return '';
      const item = this.selectedItem;
      const qty = Math.max(1, parseInt(this.simQty || 1, 10));
      if (this.activeChannel === 'atacado') {
        return [
          `⚡ *OFERTA MAJ ATACADO CNPJ — ${item.name}*`,
          `📦 Quantidade simulada: *${qty} unidade(s)* (${this.simTierLabel})`,
          `💰 Valor unitário à vista: *${this.fmtBRL(this.simUnitPrice)}*`,
          `🧾 Total do lote: *${this.simTotalText}*`,
          item.stock_qty > 0 ? `✅ Pronta entrega (${item.stock_qty} un disponíveis)` : `📦 Disponível sob encomenda`,
          ``,
          `Quer que eu reserve esse lote para o seu CNPJ?`,
        ].join('\n');
      }
      const condLabel = this.simPayment === 'pix' ? 'À Vista no PIX' : this.simPayment === '12x' ? 'Cartão em 12x' : 'Cartão em 18x';
      const montTxt = (item.assembly_optional && this.simAssembly) ? `\n🔧 Montagem incluída (+${this.fmtBRL(item.assembly_fee || 300)})` : '';
      return [
        `⚡ *OFERTA OUTLET MAJ — ${item.name}*`,
        `💳 Condição: *${condLabel}*`,
        `💰 Valor: *${this.simTotalText}*${montTxt}`,
        item.stock_qty > 0 ? `✅ Disponível a pronta entrega!` : `📦 Consulte prazo de disponibilidade`,
        ``,
        `Posso garantir essa condição para você hoje?`,
      ].join('\n');
    },

    openWhatsAppPreview() {
      this.waPreviewText = this.buildWhatsAppOffer();
      this.waPreviewOpen = true;
      this.copiedToast = false;
    },

    confirmCopyWhatsApp() {
      if (!this.waPreviewText) return;
      navigator.clipboard.writeText(this.waPreviewText).then(() => {
        this.copiedToast = true;
        setTimeout(() => { this.copiedToast = false; }, 2500);
      });
    },
  };
}

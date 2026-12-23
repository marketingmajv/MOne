/**
 * M-One Alignment Demand Filters (static/js/alignment-demand-filters.js)
 * Filtros de Direcionamento (Registrado pela Gerência, Demanda Jam, Geysa, Fauzer)
 * com contadores em tempo real e gerador de relatório ultra-objetivo para WhatsApp.
 */
function alignmentDemandFilters() {
  const initial = window.__DEMAND_FILTERS_DATA__ || {
    cycle_id: window.__CYCLE_ID__ || 0,
    counts: { acknowledged: 0, jam: 0, geysa: 0, fauzer: 0 },
    employee_tags: {},
    items_by_tag: { acknowledged: [], jam: [], geysa: [], fauzer: [] },
  };

  return {
    cycleId: initial.cycle_id || window.__CYCLE_ID__ || 0,
    cycleTitle: window.__CYCLE_TITLE__ || 'Ciclo Atual',
    activeTag: 'all',
    counts: initial.counts || { acknowledged: 0, jam: 0, geysa: 0, fauzer: 0 },
    employeeTags: initial.employee_tags || {},
    itemsByTag: initial.items_by_tag || { acknowledged: [], jam: [], geysa: [], fauzer: [] },
    reportText: '',
    copiedToast: false,
    loadingRefresh: false,

    init() {
      window.addEventListener('evaluation-saved', () => this.refreshData());
    },

    async refreshData() {
      if (!this.cycleId) return;
      this.loadingRefresh = true;
      try {
        const resp = await fetch(`/api/admin/internal/cycle/${this.cycleId}/demand-filters`);
        const json = await resp.json();
        if (resp.ok && json.success) {
          this.counts = json.counts || this.counts;
          this.employeeTags = json.employee_tags || {};
          this.itemsByTag = json.items_by_tag || this.itemsByTag;
          this.applyTableFilter();
          if (this.activeTag !== 'all') {
            this.buildObjectiveReport();
          }
        }
      } catch (e) {
        // silent fallback
      } finally {
        this.loadingRefresh = false;
      }
    },

    selectTag(tag) {
      this.activeTag = tag;
      this.copiedToast = false;
      this.applyTableFilter();
      if (tag === 'all') {
        this.reportText = '';
      } else {
        this.buildObjectiveReport();
      }
    },

    applyTableFilter() {
      const rows = document.querySelectorAll('tr.employee-row[data-emp-key]');
      rows.forEach((row) => {
        const key = row.getAttribute('data-emp-key');
        if (this.activeTag === 'all') {
          row.style.display = '';
        } else {
          const tags = this.employeeTags[key] || [];
          row.style.display = tags.includes(this.activeTag) ? '' : 'none';
        }
      });
    },

    buildObjectiveReport() {
      const titles = {
        acknowledged: '✓ REGISTRADO PELA GERÊNCIA',
        jam: '👔 DEMANDAS DIRECIONADAS — JAM',
        geysa: '💼 DEMANDAS DIRECIONADAS — GEYSA',
        fauzer: '⚡ DEMANDAS DIRECIONADAS — FAUZER',
      };
      const header = titles[this.activeTag] || 'RELATÓRIO DE DIRECIONAMENTO';
      const items = this.itemsByTag[this.activeTag] || [];
      if (items.length === 0) {
        this.reportText = `${header}\n📅 ${this.cycleTitle}\n\nNenhuma demanda marcada com este filtro neste ciclo.`;
        return;
      }
      const lines = [
        `*${header}*`,
        `📅 *${this.cycleTitle}* (${items.length} registro(s))`,
      ];

      // Agrupar por colaborador para separar visualmente nomes e demandas
      const byEmployee = new Map();
      items.forEach((it) => {
        const empName = it.employee_name || 'Colaborador';
        if (!byEmployee.has(empName)) byEmployee.set(empName, []);
        byEmployee.get(empName).push(it);
      });

      byEmployee.forEach((empItems, empName) => {
        lines.push('');
        lines.push('━━━━━━━━━━━━━━━━━━━━');
        lines.push(`👤 *${empName}*`);
        empItems.forEach((it, idx) => {
          const cleanQ = (it.question_label || '').replace(/^\d+\.\s*/, '');
          const cleanText = (it.text || '').replace(/\n{2,}/g, '\n').trim();
          const prefix = empItems.length > 1 ? `${idx + 1})` : '•';
          lines.push(`${prefix} _${cleanQ}_:`);
          lines.push(`   ${cleanText}`);
          if (idx < empItems.length - 1) lines.push('');
        });
      });

      this.reportText = lines.join('\n');
    },

    copyObjectiveReport() {
      if (!this.reportText) return;
      navigator.clipboard.writeText(this.reportText).then(() => {
        this.copiedToast = true;
        setTimeout(() => { this.copiedToast = false; }, 2500);
      });
    },
  };
}

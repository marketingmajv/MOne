/**
 * M-One Employee Quality & Social Psychology Report JS
 * Gerencia o bloco de Qualidade da Informação & Importância no Modal de Aferição.
 */
function employeeQualityReportSection() {
  return {
    cycleId: null,
    employeeKey: '',
    phone: '',
    loading: false,
    saving: false,
    suggesting: false,
    clarityScore: 4,
    depthScore: 4,
    utilityScore: 4,
    impactBadge: '🎯 Visão Estratégica',
    impactMessage: '',
    isReleased: false,
    releasedAt: '',
    whatsappMessage: '',
    copied: false,
    statusMsg: '',
    statusOk: true,

    initSection() {
      const applyTarget = (d) => {
        if (!d || !d.cycleId || !d.employeeKey) return;
        if (this.cycleId === d.cycleId && this.employeeKey === d.employeeKey) return;
        this.cycleId = d.cycleId;
        this.employeeKey = d.employeeKey;
        this.phone = d.phone || '';
        this.load();
      };
      if (window.__LAST_QUALITY_TARGET__) {
        applyTarget(window.__LAST_QUALITY_TARGET__);
      }
      window.addEventListener('m1:load-quality-report', (ev) => applyTarget(ev.detail));
      ['clarityScore', 'depthScore', 'utilityScore', 'impactBadge', 'impactMessage'].forEach((prop) => {
        this.$watch(prop, () => this.notifyParent());
      });
    },

    notifyParent() {
      window.dispatchEvent(new CustomEvent('m1:quality-updated', {
        detail: {
          clarity_score: this.clarityScore,
          depth_score: this.depthScore,
          utility_score: this.utilityScore,
          impact_badge: this.impactBadge,
          impact_message: this.impactMessage,
        }
      }));
    },

    async load() {
      if (!this.cycleId || !this.employeeKey) return;
      this.loading = true;
      this.statusMsg = '';
      try {
        const res = await fetch(`/api/relatorio/qualidade/${this.cycleId}/${this.employeeKey}`);
        const json = await res.json();
        if (json.success && json.data) {
          const q = json.data.quality || {};
          this.clarityScore = q.clarity_score || 4;
          this.depthScore = q.depth_score || 4;
          this.utilityScore = q.utility_score || 4;
          this.impactBadge = q.impact_badge || '🎯 Visão Estratégica';
          this.impactMessage = q.impact_message || '';
          this.isReleased = !!q.is_released;
          this.releasedAt = q.released_at || '';
          this.whatsappMessage = json.data.whatsapp_message || '';
          this.notifyParent();
        }
      } catch (e) {
        this.setStatus('Erro ao carregar dados de qualidade.', false);
      } finally {
        this.loading = false;
      }
    },

    async suggestWithAI() {
      if (!this.cycleId || !this.employeeKey || this.suggesting) return;
      this.suggesting = true;
      this.statusMsg = '';
      try {
        const csrfToken = document.querySelector('input[name="csrf_token"]')?.value || '';
        const res = await fetch('/api/relatorio/qualidade/sugerir-ia', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrfToken },
          body: JSON.stringify({ cycle_id: this.cycleId, employee_key: this.employeeKey }),
        });
        const json = await res.json();
        if (json.success && json.suggestion) {
          const s = json.suggestion;
          this.clarityScore = s.clarity_score || 4;
          this.depthScore = s.depth_score || 4;
          this.utilityScore = s.utility_score || 4;
          this.impactBadge = s.impact_badge || '🎯 Visão Estratégica';
          this.impactMessage = s.impact_message || '';
          this.notifyParent();
          this.setStatus('✨ Sugestão gerada! Revise e clique em Salvar & Liberar.', true);
        } else {
          this.setStatus(json.error || 'Falha ao gerar sugestão.', false);
        }
      } catch (e) {
        this.setStatus('Erro de conexão com a IA.', false);
      } finally {
        this.suggesting = false;
      }
    },

    async save(releaseNow) {
      if (!this.cycleId || !this.employeeKey || this.saving) return;
      this.saving = true;
      this.statusMsg = '';
      try {
        const csrfToken = document.querySelector('input[name="csrf_token"]')?.value || '';
        const res = await fetch('/api/relatorio/qualidade/salvar', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrfToken },
          body: JSON.stringify({
            cycle_id: this.cycleId,
            employee_key: this.employeeKey,
            clarity_score: this.clarityScore,
            depth_score: this.depthScore,
            utility_score: this.utilityScore,
            impact_badge: this.impactBadge,
            impact_message: this.impactMessage,
            is_released: !!releaseNow,
          }),
        });
        const json = await res.json();
        if (json.success && json.data) {
          const q = json.data.quality || {};
          this.isReleased = !!q.is_released;
          this.releasedAt = q.released_at || '';
          this.whatsappMessage = json.data.whatsapp_message || '';
          this.setStatus(json.message || 'Salvo com sucesso!', true);
        } else {
          this.setStatus(json.error || 'Erro ao salvar.', false);
        }
      } catch (e) {
        this.setStatus('Erro de conexão ao salvar.', false);
      } finally {
        this.saving = false;
      }
    },

    copyWhatsApp() {
      if (!this.whatsappMessage) return;
      navigator.clipboard.writeText(this.whatsappMessage).then(() => {
        this.copied = true;
        setTimeout(() => { this.copied = false; }, 2200);
      });
    },

    openWhatsApp() {
      if (!this.whatsappMessage) return;
      let digits = (this.phone || '').replace(/\D/g, '');
      if (digits && !digits.startsWith('55') && digits.length <= 11) {
        digits = '55' + digits;
      }
      const encoded = encodeURIComponent(this.whatsappMessage);
      const url = digits ? `https://wa.me/${digits}?text=${encoded}` : `https://wa.me/?text=${encoded}`;
      window.open(url, '_blank');
    },

    setStatus(msg, ok) {
      this.statusMsg = msg;
      this.statusOk = !!ok;
      setTimeout(() => { this.statusMsg = ''; }, 4500);
    },
  };
}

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

window.buildEmployeeUnifiedWhatsAppText = function (ctx) {
  const {
    empName, role, cycleTitle, questions, qActions,
    agreementsJamGeysa, agreementsFauzer, managerEvaluations
  } = ctx;
  const firstName = (empName || 'Colaborador').split(' ')[0];
  let txt = `📋 *DEVOLUTIVA DE ALINHAMENTO SEMANAL — MAJ MOBILIDADE*\n`;
  txt += `👤 *Colaborador:* ${empName} (${role})\n`;
  txt += `📅 *Ciclo:* ${cycleTitle}\n\n`;
  txt += `Olá, *${firstName}*! A Diretoria analisou seu relatório semanal. Segue a devolutiva e os encaminhamentos:\n\n`;

  (questions || []).forEach((q, idx) => {
    const act = (qActions && qActions[String(q.id)]) || {};
    const ans = (q.provided_answer || '').trim();
    const hasFeedback = !!(act.employee_feedback && act.employee_feedback.trim());
    const hasDemands = !!(act.has_jam || act.has_geysa || act.has_fauzer);
    if (ans || hasFeedback || act.acknowledged || hasDemands) {
      txt += `*${idx + 1}. ${q.label}*\n`;
      if (ans) {
        const shortAns = ans.replace(/\n+/g, ' ').substring(0, 160);
        txt += `📥 *Seu relato:* _${shortAns}${ans.length > 160 ? '...' : ''}_\n`;
      }
      if (hasFeedback) {
        txt += `💬 *Devolutiva da Gerência:* ${act.employee_feedback.trim()}\n`;
      } else if (act.acknowledged) {
        txt += `✅ *Devolutiva da Gerência:* Registrado e acompanhado pela Diretoria.\n`;
      }
      if (act.has_jam) {
        txt += `👔 *Encaminhado ao Jam:* ${(act.demand_jam || '').trim() || 'Em tratativa pela Diretoria.'}\n`;
      }
      if (act.has_geysa) {
        txt += `💼 *Encaminhado à Geysa:* ${(act.demand_geysa || '').trim() || 'Em tratativa pela Gerência.'}\n`;
      }
      if (act.has_fauzer) {
        txt += `⚡ *Encaminhado ao Fauzer:* ${(act.demand_fauzer || '').trim() || 'Em tratativa em Sistemas/Processos.'}\n`;
      }
      txt += `\n`;
    }
  });

  const mgrLabels = { jam: '👔 Jam', geysa: '💼 Geysa', fauzer: '⚡ Fauzer' };
  const statusLabels = { approved: 'Aprovado', attention: 'Em Atenção', critical: 'Crítico', pending: 'Pendente' };
  const mgrLines = [];
  if (managerEvaluations && typeof managerEvaluations === 'object') {
    ['jam', 'geysa', 'fauzer'].forEach((k) => {
      const m = managerEvaluations[k];
      if (m && ((m.diagnosis && m.diagnosis.trim()) || (m.status && m.status !== 'pending'))) {
        const st = statusLabels[m.status] || m.status || 'Pendente';
        const diag = (m.diagnosis || '').trim();
        mgrLines.push(`• ${mgrLabels[k]} (${st})${diag ? ': ' + diag : ''}`);
      }
    });
  }
  if (mgrLines.length > 0) {
    txt += `🏛️ *Parecer da Liderança:*\n${mgrLines.join('\n')}\n\n`;
  }

  if (agreementsJamGeysa || agreementsFauzer) {
    txt += `📌 *Combinados para a Próxima Semana:*\n`;
    if (agreementsJamGeysa && agreementsJamGeysa.trim()) txt += `• ${agreementsJamGeysa.trim()}\n`;
    if (agreementsFauzer && agreementsFauzer.trim()) txt += `• ${agreementsFauzer.trim()}\n`;
    txt += `\n`;
  }
  txt += `Contamos com seu empenho e foco em excelência! 🚀`;
  return txt.trim();
};

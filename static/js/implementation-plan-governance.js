/**
 * static/js/implementation-plan-governance.js
 * Módulo de Governança e Controles de Gestão Interna (M-One)
 * - Liberação de deliberações da gerência (Jam, Geysa, Fauzer)
 * - Liberação/Bloqueio de edição de respostas de ciclos anteriores
 * - Aprovação/Recusa de solicitações de edição de colaboradores
 */

(function (window) {
  'use strict';

  function getCsrfToken() {
    return document.querySelector('input[name="csrf_token"]')?.value || '';
  }

  const ImplementationPlanGovernance = {
    async toggleCycleFeedback(cycleId, release) {
      const verb = release ? 'liberar' : 'ocultar';
      if (!confirm(`Deseja ${verb} a visualização das deliberações e feedbacks da diretoria para todos os colaboradores deste ciclo?`)) {
        return;
      }
      try {
        const res = await fetch('/api/gestao-interna/toggle-feedback-ciclo', {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            'X-CSRFToken': getCsrfToken()
          },
          body: JSON.stringify({ cycle_id: cycleId, release: Boolean(release) })
        });
        const d = await res.json();
        if (d.success) {
          alert(`✅ Sucesso! Deliberações do Ciclo ${d.released ? 'liberadas para visualização dos colaboradores' : 'ocultadas dos colaboradores'}.`);
          window.location.reload();
        } else {
          alert('❌ Erro: ' + (d.message || 'Falha ao alterar liberação de deliberações.'));
        }
      } catch (err) {
        alert('Erro de conexão ao alterar deliberações: ' + (err.message || err));
      }
    },

    async toggleCycleEdit(cycleId, unlock) {
      const verb = unlock ? 'liberar' : 'bloquear';
      if (!confirm(`Deseja ${verb} a edição em lote de respostas para TODOS os colaboradores deste ciclo?`)) {
        return;
      }
      try {
        const res = await fetch('/api/gestao-interna/toggle-edicao-ciclo', {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            'X-CSRFToken': getCsrfToken()
          },
          body: JSON.stringify({ cycle_id: cycleId, unlock: Boolean(unlock) })
        });
        const d = await res.json();
        if (d.success) {
          alert(`✅ Sucesso! Edição em lote ${d.unlocked ? 'liberada para todos os colaboradores' : 'bloqueada com sucesso'}.`);
          window.location.reload();
        } else {
          alert('❌ Erro: ' + (d.message || 'Falha ao alterar status de edição do ciclo.'));
        }
      } catch (err) {
        alert('Erro de conexão ao alterar liberação de edição: ' + (err.message || err));
      }
    },

    async toggleEmployeeEdit(cycleId, employeeKey, unlock) {
      const verb = unlock ? 'liberar' : 'bloquear';
      if (!confirm(`Deseja ${verb} a edição do relatório para o colaborador @${employeeKey}?`)) {
        return;
      }
      try {
        const res = await fetch('/api/gestao-interna/toggle-edicao-colaborador', {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            'X-CSRFToken': getCsrfToken()
          },
          body: JSON.stringify({ cycle_id: cycleId, employee_key: employeeKey, unlock: Boolean(unlock) })
        });
        const d = await res.json();
        if (d.success) {
          alert(`✅ Edição de @${employeeKey} ${d.is_edit_unlocked ? 'liberada com sucesso' : 'bloqueada com sucesso'}!`);
          window.location.reload();
        } else {
          alert('❌ Erro: ' + (d.message || 'Falha ao atualizar liberação do colaborador.'));
        }
      } catch (err) {
        alert('Erro de conexão ao alterar edição do colaborador: ' + (err.message || err));
      }
    },

    async decideEditRequest(cycleId, employeeKey, decision) {
      const actionName = decision === 'approved' ? 'Aprovar e Liberar Edição' : 'Recusar Pedido de Edição';
      if (!confirm(`Deseja confirmar a ação: "${actionName}" para @${employeeKey}?`)) {
        return;
      }
      try {
        const res = await fetch('/api/gestao-interna/decidir-solicitacao-edicao', {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            'X-CSRFToken': getCsrfToken()
          },
          body: JSON.stringify({ cycle_id: cycleId, employee_key: employeeKey, decision: decision })
        });
        const d = await res.json();
        if (d.success) {
          alert(`✅ Solicitação de @${employeeKey}: ${decision === 'approved' ? 'Aprovada e Edição Liberada' : 'Recusada'}!`);
          window.location.reload();
        } else {
          alert('❌ Erro: ' + (d.message || 'Falha ao processar solicitação de edição.'));
        }
      } catch (err) {
        alert('Erro de conexão ao processar solicitação: ' + (err.message || err));
      }
    },

    syncFeedbackBadgeDom(employeeKey, isReleased) {
      const btn = document.querySelector(`[data-feedback-badge="${employeeKey}"]`);
      if (!btn) return;
      btn.setAttribute('data-released', isReleased ? 'true' : 'false');
      btn.setAttribute(
        'title',
        isReleased
          ? 'Feedback já enviado/liberado ao colaborador. Clique para desmarcar.'
          : 'Feedback ainda não marcado como enviado. Clique para marcar.'
      );
      btn.style.background = isReleased ? 'rgba(16, 185, 129, 0.16)' : 'rgba(148, 163, 184, 0.12)';
      btn.style.borderColor = isReleased ? 'rgba(16, 185, 129, 0.45)' : 'rgba(148, 163, 184, 0.35)';
      btn.style.color = isReleased ? '#10b981' : 'var(--muted, #94a3b8)';
      const spans = btn.querySelectorAll('span');
      if (spans.length >= 2) {
        spans[0].textContent = isReleased ? '💬' : '⏳';
        spans[1].textContent = isReleased ? 'Feedback Enviado' : 'Sem Feedback';
      }
    },

    async toggleEmployeeFeedbackBadge(cycleId, employeeKey, _nextVal, btnEl) {
      const currentReleased = btnEl?.getAttribute('data-released') === 'true';
      const targetVal = !currentReleased;
      if (btnEl) btnEl.style.opacity = '0.6';
      try {
        const res = await fetch('/api/relatorio/toggle-liberacao', {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            'X-CSRFToken': getCsrfToken()
          },
          body: JSON.stringify({
            cycle_id: cycleId,
            employee_key: employeeKey,
            is_released: targetVal,
            source: 'table_badge'
          })
        });
        const d = await res.json();
        if (d.success) {
          this.syncFeedbackBadgeDom(employeeKey, Boolean(d.is_feedback_released));
        } else {
          alert('❌ Erro: ' + (d.error || 'Falha ao atualizar status do feedback.'));
        }
      } catch (err) {
        alert('Erro de conexão ao atualizar feedback: ' + (err.message || err));
      } finally {
        if (btnEl) btnEl.style.opacity = '1';
      }
    },

    buildFauzerManagementWhatsAppText(formEl, cycleTitle) {
      if (!formEl) return '';
      let txt = `📋 *RELATÓRIO SEMANAL — FAUZER (SISTEMAS, PROCESSOS & MARKETING)*\n`;
      txt += `📅 *Ciclo:* ${cycleTitle || 'Ciclo Ativo'}\n\n`;
      let count = 0;
      formEl.querySelectorAll('textarea[name]').forEach((ta) => {
        const val = (ta.value || '').trim();
        if (!val) return;
        const labelEl = formEl.querySelector(`label[for="${ta.id}"]`);
        const label = labelEl ? labelEl.textContent.trim() : ta.name;
        count++;
        txt += `*${label}*\n${val}\n\n`;
      });
      if (count === 0) {
        return '';
      }
      txt += `Enviado à Diretoria (Jam & Geysa) via M-One ⚡`;
      return txt.trim();
    },

    copyFauzerReportToManagement(formEl, cycleTitle) {
      const txt = this.buildFauzerManagementWhatsAppText(formEl, cycleTitle);
      if (!txt) {
        alert('Preencha ao menos uma resposta antes de copiar para a Gerência.');
        return;
      }
      navigator.clipboard.writeText(txt).then(() => {
        alert('📋 Relatório copiado! Pronto para colar no WhatsApp da Gerência.');
      }).catch((err) => {
        alert('Não foi possível copiar automaticamente: ' + err);
      });
    },

    sendFauzerReportWhatsApp(formEl, cycleTitle) {
      const txt = this.buildFauzerManagementWhatsAppText(formEl, cycleTitle);
      if (!txt) {
        alert('Preencha ao menos uma resposta antes de enviar para a Gerência.');
        return;
      }
      window.open(`https://api.whatsapp.com/send?text=${encodeURIComponent(txt)}`, '_blank');
    }
  };

  window.ImplementationPlanGovernance = ImplementationPlanGovernance;
})(window);


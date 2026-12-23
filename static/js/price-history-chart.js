/**
 * M-One Product Price History Chart Component (static/js/price-history-chart.js)
 * Renderiza gráfico de linhas (Chart.js v4), cards resumo e tabela de eventos
 * para os modais de edição de Atacado e Varejo (Outlet).
 */
(function () {
  let _chartInstance = null;
  let _state = {
    channel: 'atacado',
    itemId: null,
    period: 'all',
    showRetailRef: false,
    lastData: null,
  };

  function fmtBRL(val) {
    const num = Number(val);
    if (!Number.isFinite(num) || num <= 0) return '—';
    return num.toLocaleString('pt-BR', { style: 'currency', currency: 'BRL' });
  }

  function fmtDateLabel(iso) {
    if (!iso) return '—';
    const d = new Date(iso);
    if (isNaN(d.getTime())) return iso.slice(0, 10);
    return d.toLocaleDateString('pt-BR', { day: '2-digit', month: '2-digit' });
  }

  function fmtDateTime(iso) {
    if (!iso) return '—';
    const d = new Date(iso);
    if (isNaN(d.getTime())) return iso;
    return d.toLocaleString('pt-BR', {
      day: '2-digit',
      month: '2-digit',
      year: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
    });
  }

  function sourceBadge(src) {
    const map = {
      initial_snapshot: ['📌 Base Original', 'rgba(148, 163, 184, 0.16)', '#cbd5e1'],
      historical_import: ['📊 Planilha Histórica', 'rgba(59, 130, 246, 0.16)', '#60a5fa'],
      sheet_sync: ['🔄 Sync Planilha', 'rgba(16, 185, 129, 0.16)', '#34d399'],
      webhook_apps_script: ['⚡ Webhook Planilha', 'rgba(245, 158, 11, 0.16)', '#fbbf24'],
      manual_edit: ['✏️ Edição Manual', 'rgba(168, 85, 247, 0.16)', '#c084fc'],
    };
    const [label, bg, color] = map[src] || [src || 'Sistema', 'rgba(148,163,184,0.16)', '#cbd5e1'];
    return `<span style="display:inline-block;padding:2px 8px;border-radius:999px;font-size:0.7rem;font-weight:700;background:${bg};color:${color};white-space:nowrap;">${label}</span>`;
  }

  function renderSummary(summary) {
    const elCur = document.getElementById('phCardCurrent');
    const elMin = document.getElementById('phCardMin');
    const elMax = document.getElementById('phCardMax');
    const elVar = document.getElementById('phCardVar');
    if (elCur) elCur.textContent = fmtBRL(summary.current_price);
    if (elMin) elMin.textContent = fmtBRL(summary.min_price);
    if (elMax) elMax.textContent = fmtBRL(summary.max_price);
    if (elVar) {
      const pct = Number(summary.variation_percent || 0);
      const amt = Number(summary.variation_amount || 0);
      const sign = pct > 0 ? '+' : '';
      const color = pct > 0 ? '#f59e0b' : pct < 0 ? '#10b981' : '#94a3b8';
      elVar.style.color = color;
      elVar.textContent = `${sign}${pct.toFixed(2)}% (${sign}${fmtBRL(amt).replace('—', 'R$ 0,00')})`;
    }
  }

  function renderTable(events) {
    const tbody = document.getElementById('phEventsTbody');
    if (!tbody) return;
    if (!events || events.length === 0) {
      tbody.innerHTML = '<tr><td colspan="6" style="text-align:center;padding:18px;color:var(--muted,#94a3b8);">Nenhum registro de alteração encontrado para este período.</td></tr>';
      return;
    }
    const reversed = [...events].reverse();
    tbody.innerHTML = reversed
      .map((ev) => {
        const prevTxt = ev.previous_price_outlet ? fmtBRL(ev.previous_price_outlet) : '—';
        const newTxt = fmtBRL(ev.price_outlet);
        const pct = Number(ev.delta_percent || 0);
        const amt = Number(ev.delta_amount || 0);
        let deltaHtml = '<span style="color:var(--muted,#94a3b8);">Marco Inicial</span>';
        if (ev.previous_price_outlet !== null && ev.previous_price_outlet !== undefined) {
          const sign = amt > 0 ? '+' : '';
          const col = amt > 0 ? '#f59e0b' : amt < 0 ? '#10b981' : '#94a3b8';
          deltaHtml = `<span style="color:${col};font-weight:700;">${sign}${pct.toFixed(2)}% (${sign}${fmtBRL(amt)})</span>`;
        }
        const obs = ev.notes ? `<div style="font-size:0.69rem;color:var(--muted,#94a3b8);margin-top:2px;">${ev.notes}</div>` : '';
        return `
          <tr style="border-bottom:1px solid var(--line,#334155);">
            <td style="padding:8px 10px;white-space:nowrap;color:var(--text,#f8fafc);font-size:0.76rem;">${fmtDateTime(ev.created_at)}</td>
            <td style="padding:8px 10px;">${sourceBadge(ev.source)}${obs}</td>
            <td style="padding:8px 10px;color:var(--muted,#94a3b8);font-size:0.78rem;white-space:nowrap;">${prevTxt}</td>
            <td style="padding:8px 10px;color:var(--text,#f8fafc);font-weight:700;font-size:0.8rem;white-space:nowrap;">${newTxt}</td>
            <td style="padding:8px 10px;font-size:0.76rem;white-space:nowrap;">${deltaHtml}</td>
            <td style="padding:8px 10px;color:var(--muted,#94a3b8);font-size:0.76rem;">${ev.changed_by || 'Sistema'}</td>
          </tr>`;
      })
      .join('');
  }

  function renderChart(events) {
    const canvas = document.getElementById('priceHistoryChartCanvas');
    const emptyBox = document.getElementById('phEmptyState');
    if (!canvas) return;

    if (_chartInstance) {
      _chartInstance.destroy();
      _chartInstance = null;
    }

    if (!events || events.length === 0 || typeof Chart === 'undefined') {
      canvas.style.display = 'none';
      if (emptyBox) emptyBox.style.display = 'flex';
      return;
    }

    canvas.style.display = 'block';
    if (emptyBox) emptyBox.style.display = 'none';

    const labels = events.map((e) => fmtDateLabel(e.created_at));
    const mainLabel = _state.channel === 'atacado' ? 'Atacado À Vista (R$)' : 'Varejo PIX (R$)';
    const datasets = [
      {
        label: mainLabel,
        data: events.map((e) => e.price_outlet),
        borderColor: '#00cc88',
        backgroundColor: 'rgba(0, 204, 136, 0.14)',
        borderWidth: 2.5,
        pointRadius: 5,
        pointHoverRadius: 7,
        pointBackgroundColor: '#00cc88',
        pointBorderColor: '#0f172a',
        pointBorderWidth: 2,
        tension: 0.25,
        fill: true,
      },
    ];

    if (_state.showRetailRef) {
      const cross = _state.lastData?.cross_channel || {};
      const crossSeries = cross.series || [];
      let refData = [];
      let refLabel = _state.channel === 'atacado' ? 'Ref. Varejo (R$)' : 'Ref. Atacado (R$)';
      const refColor = _state.channel === 'atacado' ? '#3b82f6' : '#8b5cf6';

      if (crossSeries.length > 0) {
        // Alinha cada ponto do canal principal com o preço mais recente do canal oposto naquela data
        refData = events.map((ev) => {
          const evTs = new Date(ev.created_at).getTime();
          let matched = null;
          for (const cs of crossSeries) {
            const csTs = new Date(cs.created_at).getTime();
            if (!isNaN(csTs) && !isNaN(evTs) && csTs <= evTs + 86400000) {
              matched = cs.price_outlet;
            }
          }
          if (matched === null && crossSeries.length > 0) {
            matched = crossSeries[crossSeries.length - 1].price_outlet;
          }
          return matched && matched > 0 ? matched : null;
        });
      } else if (_state.channel === 'atacado') {
        refData = events.map((e) => (e.price_original > 0 ? e.price_original : null));
      }

      if (refData.some((v) => v !== null)) {
        datasets.push({
          label: refLabel,
          data: refData,
          borderColor: refColor,
          backgroundColor: 'rgba(59, 130, 246, 0.08)',
          borderWidth: 2.2,
          borderDash: [6, 4],
          pointRadius: 4,
          pointHoverRadius: 6,
          pointBackgroundColor: refColor,
          tension: 0.25,
          fill: false,
          spanGaps: true,
        });
      }
    }

    _chartInstance = new Chart(canvas.getContext('2d'), {
      type: 'line',
      data: { labels, datasets },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        interaction: { mode: 'index', intersect: false },
        plugins: {
          legend: {
            display: true,
            labels: { color: '#cbd5e1', font: { size: 11, weight: 'bold' } },
          },
          tooltip: {
            backgroundColor: '#0f172a',
            titleColor: '#f8fafc',
            bodyColor: '#cbd5e1',
            borderColor: '#334155',
            borderWidth: 1,
            callbacks: {
              afterTitle: (items) => {
                const idx = items[0]?.dataIndex ?? 0;
                return events[idx]?.notes || '';
              },
              label: (ctx) => `${ctx.dataset.label}: ${fmtBRL(ctx.parsed.y)}`,
            },
          },
        },
        scales: {
          x: {
            grid: { color: 'rgba(51, 65, 85, 0.45)' },
            ticks: { color: '#94a3b8', font: { size: 11 } },
          },
          y: {
            grid: { color: 'rgba(51, 65, 85, 0.45)' },
            ticks: {
              color: '#94a3b8',
              font: { size: 11 },
              callback: (v) => 'R$ ' + Number(v).toLocaleString('pt-BR'),
            },
          },
        },
      },
    });
  }

  function updateCrossRefButton() {
    const btn = document.getElementById('phToggleCrossRefBtn');
    const hint = document.getElementById('phCrossRefHint');
    const isAtacado = _state.channel === 'atacado';
    const targetLabel = isAtacado ? 'Varejo' : 'Atacado';
    if (hint) {
      hint.textContent = isAtacado
        ? '⚖️ Comparativo: sobreponha o preço de Varejo no gráfico de Atacado'
        : '⚖️ Comparativo: sobreponha o preço de Atacado no gráfico de Varejo';
    }
    if (btn) {
      btn.textContent = _state.showRetailRef ? `✅ Comparando com ${targetLabel}` : `⚖️ Comparar com ${targetLabel}`;
      btn.style.background = _state.showRetailRef ? '#3b82f6' : 'var(--panel, #0f172a)';
      btn.style.color = _state.showRetailRef ? '#ffffff' : '#3b82f6';
      btn.style.borderColor = '#3b82f6';
    }
  }

  async function load(channel, itemId, period) {
    if (!itemId) return;
    _state.channel = channel || 'atacado';
    _state.itemId = itemId;
    if (period) _state.period = period;

    updatePeriodButtons();
    updateCrossRefButton();
    const statusEl = document.getElementById('phLoadingState');
    if (statusEl) statusEl.style.display = 'inline-block';

    try {
      const resp = await fetch(`/api/price-history/${_state.channel}/${_state.itemId}?period=${_state.period}`);
      const json = await resp.json();
      if (!resp.ok || !json.success) {
        throw new Error(json.error || 'Erro ao carregar histórico');
      }
      _state.lastData = json;
      renderSummary(json.summary || {});
      renderChart(json.events || []);
      renderTable(json.events || []);
    } catch (err) {
      const tbody = document.getElementById('phEventsTbody');
      if (tbody) {
        tbody.innerHTML = `<tr><td colspan="6" style="text-align:center;padding:16px;color:#ef4444;">${err.message}</td></tr>`;
      }
    } finally {
      if (statusEl) statusEl.style.display = 'none';
    }
  }

  function updatePeriodButtons() {
    document.querySelectorAll('[data-ph-period]').forEach((btn) => {
      const active = btn.getAttribute('data-ph-period') === _state.period;
      btn.style.background = active ? '#00cc88' : 'var(--panel2, #1e293b)';
      btn.style.color = active ? '#000' : 'var(--text, #f8fafc)';
      btn.style.fontWeight = active ? '800' : '600';
      btn.style.borderColor = active ? '#00cc88' : 'var(--line, #334155)';
    });
  }

  document.addEventListener('click', (e) => {
    const btn = e.target.closest('[data-ph-period]');
    if (btn && _state.itemId) {
      load(_state.channel, _state.itemId, btn.getAttribute('data-ph-period'));
    }
  });

  document.addEventListener('click', (e) => {
    const crossBtn = e.target.closest('#phToggleCrossRefBtn');
    if (crossBtn) {
      _state.showRetailRef = !_state.showRetailRef;
      updateCrossRefButton();
      if (_state.lastData) {
        renderChart(_state.lastData.events || []);
      }
    }
  });

  window.addEventListener('mone-load-price-history', (e) => {
    const detail = e.detail || {};
    if (detail.itemId) {
      setTimeout(() => load(detail.channel || 'atacado', detail.itemId, _state.period), 60);
    }
  });

  function switchOutletTab(tab) {
    const formPanel = document.getElementById('outletFormTabPanel');
    const histPanel = document.getElementById('outletHistoryTabPanel');
    const btnForm = document.getElementById('outletTabBtnForm');
    const btnHist = document.getElementById('outletTabBtnHistory');
    const isHist = tab === 'history';
    if (formPanel) formPanel.style.display = isHist ? 'none' : 'block';
    if (histPanel) histPanel.style.display = isHist ? 'block' : 'none';
    if (btnForm) {
      btnForm.style.background = isHist ? 'var(--panel, #0f172a)' : '#00cc88';
      btnForm.style.color = isHist ? 'var(--text, #f8fafc)' : '#000';
      btnForm.style.fontWeight = isHist ? '600' : '800';
      btnForm.style.borderColor = isHist ? 'var(--line, #334155)' : '#00cc88';
    }
    if (btnHist) {
      btnHist.style.background = isHist ? '#00cc88' : 'var(--panel, #0f172a)';
      btnHist.style.color = isHist ? '#000' : 'var(--text, #f8fafc)';
      btnHist.style.fontWeight = isHist ? '800' : '600';
      btnHist.style.borderColor = isHist ? '#00cc88' : 'var(--line, #334155)';
    }
    if (isHist) {
      const idEl = document.getElementById('outlet_form_id');
      if (idEl && idEl.value) load('outlet', idEl.value, _state.period);
    }
  }

  document.addEventListener('click', (e) => {
    if (e.target.closest('[onclick*="openOutletEditModal"], [onclick*="openOutletCreateModal"]')) {
      setTimeout(() => {
        const tabsBar = document.getElementById('outletModalTabsBar');
        const idEl = document.getElementById('outlet_form_id');
        if (tabsBar) tabsBar.style.display = (idEl && idEl.value) ? 'flex' : 'none';
        switchOutletTab('form');
      }, 20);
    }
  });

  window.MOnePriceHistory = { load, switchOutletTab };
})();

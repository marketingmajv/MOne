/**
 * M-One Pricing Sheet Audit & Sync UI (static/js/pricing-sheet-audit.js)
 */
(function () {
  function fmtBRL(v) {
    if (v === null || v === undefined || Number.isNaN(Number(v))) return '—';
    return 'R$ ' + Number(v).toLocaleString('pt-BR', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  }

  function badgeHtml(status) {
    if (status === 'ok') {
      return '<span style="padding:3px 8px;border-radius:999px;font-size:0.72rem;font-weight:700;background:rgba(16,185,129,0.16);color:#10b981;">✅ Igual</span>';
    }
    if (status === 'price_diff') {
      return '<span style="padding:3px 8px;border-radius:999px;font-size:0.72rem;font-weight:700;background:rgba(245,158,11,0.18);color:#f59e0b;">⚠️ Divergente</span>';
    }
    if (status === 'missing_in_db') {
      return '<span style="padding:3px 8px;border-radius:999px;font-size:0.72rem;font-weight:700;background:rgba(239,68,68,0.18);color:#ef4444;">➕ Ausente no canal</span>';
    }
    return '<span style="padding:3px 8px;border-radius:999px;font-size:0.72rem;font-weight:700;background:rgba(148,163,184,0.16);color:var(--muted);">ℹ️ Só no canal</span>';
  }

  function renderOutletTable(items) {
    const rows = items.map((i) => {
      const multiTag = i.has_multi_prices ? ' <small style="color:#38bdf8;">(multi-preços preservados)</small>' : '';
      const sheetCell = i.status === 'not_in_sheet'
        ? '<span style="color:var(--muted);font-size:0.78rem;">Estoque final / fora de promoção (mantém canal)</span>'
        : `${fmtBRL(i.sheet_price)} <small>(12x ${fmtBRL(i.sheet_p12)})</small>`;
      return `
      <tr style="border-bottom:1px solid var(--line);">
        <td style="padding:8px 10px;font-weight:700;color:var(--text);">${i.model}${multiTag}</td>
        <td style="padding:8px 10px;">${badgeHtml(i.status)}</td>
        <td style="padding:8px 10px;color:var(--muted);">${fmtBRL(i.db_price)} <small>(12x ${fmtBRL(i.db_p12)})</small></td>
        <td style="padding:8px 10px;font-weight:700;color:#10b981;">${sheetCell}</td>
      </tr>`;
    }).join('');
    return `
      <table style="width:100%;border-collapse:collapse;font-size:0.84rem;margin-top:8px;">
        <thead>
          <tr style="text-align:left;color:var(--muted);border-bottom:1px solid var(--line);">
            <th style="padding:8px 10px;">Modelo</th>
            <th style="padding:8px 10px;">Status</th>
            <th style="padding:8px 10px;">Atual no Outlet</th>
            <th style="padding:8px 10px;">Planilha (Varejopromoção)</th>
          </tr>
        </thead>
        <tbody>${rows}</tbody>
      </table>`;
  }

  function renderAtacadoTable(items) {
    const rows = items.map((i) => `
      <tr style="border-bottom:1px solid var(--line);">
        <td style="padding:8px 10px;font-weight:700;color:var(--text);">${i.model}</td>
        <td style="padding:8px 10px;">${badgeHtml(i.status)}</td>
        <td style="padding:8px 10px;color:var(--muted);">${fmtBRL(i.db_price)}</td>
        <td style="padding:8px 10px;font-weight:700;color:#10b981;">${fmtBRL(i.sheet_price)}</td>
      </tr>
    `).join('');
    return `
      <table style="width:100%;border-collapse:collapse;font-size:0.84rem;margin-top:8px;">
        <thead>
          <tr style="text-align:left;color:var(--muted);border-bottom:1px solid var(--line);">
            <th style="padding:8px 10px;">Modelo</th>
            <th style="padding:8px 10px;">Status</th>
            <th style="padding:8px 10px;">Atual no Atacado</th>
            <th style="padding:8px 10px;">Planilha (Atacado)</th>
          </tr>
        </thead>
        <tbody>${rows}</tbody>
      </table>`;
  }

  function appsScriptSnippet() {
    const webhookUrl = window.location.origin + '/api/webhook/pricing-sheet-sync';
    return `function onEditTrigger(e) {
  if (!e || !e.source) return;
  var sheetName = e.source.getActiveSheet().getName();
  if (sheetName !== 'Atacado' && sheetName.indexOf('Varejo') === -1) return;
  UrlFetchApp.fetch('${webhookUrl}', {
    method: 'post',
    contentType: 'application/json',
    headers: { 'X-Webhook-Secret': 'SEU_CRON_SECRET' },
    payload: JSON.stringify({ sheet: sheetName, editor: Session.getActiveUser().getEmail() || 'Planilha' }),
    muteHttpExceptions: true
  });
}`;
  }

  async function loadPricingAudit() {
    const body = document.getElementById('pricingAuditBody');
    if (!body) return;
    body.innerHTML = '<div style="text-align:center;padding:36px;color:var(--muted);">Consultando planilha Google Sheets e comparando com o Supabase...</div>';
    try {
      const res = await fetch('/api/admin/pricing-sheet/audit');
      const data = await res.json();
      if (!data.ok) throw new Error(data.error || 'Erro ao auditar');
      const r = data.report;
      const locks = data.locks || {};
      const canLocks = Boolean(data.can_manage_locks);
      const lockBanner = canLocks ? `
        <div style="margin-bottom:14px;padding:12px 14px;border-radius:12px;background:var(--panel2);border:1px solid var(--line);display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:10px;">
          <div>
            <span style="font-weight:700;color:var(--text);">🔒 Trava de Edição Manual (Itens da Planilha)</span>
            <span style="margin-left:6px;padding:2px 8px;border-radius:999px;font-size:0.7rem;font-weight:700;background:rgba(139,92,246,0.18);color:#c4b5fd;">🧪 Beta Restrito</span>
            <div style="font-size:0.76rem;color:var(--muted);margin-top:2px;">Quando ativa, impede alterar preço principal no painel para modelos presentes na planilha.</div>
          </div>
          <div style="display:flex;gap:8px;flex-wrap:wrap;">
            <button type="button" class="btn" onclick="toggleChannelPriceLock('outlet', ${!locks.outlet_locked})"
              style="font-weight:700;border:1px solid ${locks.outlet_locked ? 'rgba(245,158,11,0.45)' : 'rgba(16,185,129,0.45)'};color:${locks.outlet_locked ? '#f59e0b' : '#10b981'};">
              ${locks.outlet_locked ? '🔒 Outlet: TRAVADO' : '🔓 Outlet: LIBERADO'}
            </button>
            <button type="button" class="btn" onclick="toggleChannelPriceLock('atacado', ${!locks.atacado_locked})"
              style="font-weight:700;border:1px solid ${locks.atacado_locked ? 'rgba(245,158,11,0.45)' : 'rgba(16,185,129,0.45)'};color:${locks.atacado_locked ? '#f59e0b' : '#10b981'};">
              ${locks.atacado_locked ? '🔒 Atacado: TRAVADO' : '🔓 Atacado: LIBERADO'}
            </button>
          </div>
        </div>` : '';
      body.innerHTML = `
        ${lockBanner}
        <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:12px;margin-bottom:18px;">
          <div style="padding:14px;border-radius:12px;background:var(--panel2);border:1px solid var(--line);">
            <div style="font-size:0.74rem;color:var(--muted);font-weight:700;text-transform:uppercase;">Outlet (Varejopromoção)</div>
            <div style="margin-top:6px;font-size:0.95rem;font-weight:700;color:var(--text);">
              ⚠️ ${r.outlet.diff_count} divergente(s) • ➕ ${r.outlet.missing_count} ausente(s) • ✅ ${r.outlet.ok_count} OK
            </div>
          </div>
          <div style="padding:14px;border-radius:12px;background:var(--panel2);border:1px solid var(--line);">
            <div style="font-size:0.74rem;color:var(--muted);font-weight:700;text-transform:uppercase;">Atacado (Aba Atacado)</div>
            <div style="margin-top:6px;font-size:0.95rem;font-weight:700;color:var(--text);">
              ⚠️ ${r.atacado.diff_count} divergente(s) • ➕ ${r.atacado.missing_count} ausente(s) • ✅ ${r.atacado.ok_count} OK
            </div>
          </div>
        </div>
        <h4 style="margin:10px 0 4px;font-size:0.95rem;color:var(--text);">🏷️ Outlet — Aba Varejopromoção</h4>
        ${renderOutletTable(r.outlet.items)}
        <h4 style="margin:20px 0 4px;font-size:0.95rem;color:var(--text);">🏢 Atacado — Aba Atacado</h4>
        ${renderAtacadoTable(r.atacado.items)}
        <div id="pricingAppsScriptBox" style="display:none;margin-top:18px;padding:14px;border-radius:12px;background:var(--panel2);border:1px solid var(--line);">
          <div style="font-size:0.82rem;font-weight:700;color:var(--text);margin-bottom:6px;">Google Apps Script (Extensões &gt; Apps Script &gt; Acionador instalável Ao Editar):</div>
          <pre style="margin:0;padding:10px;border-radius:8px;background:#0b1120;color:#e2e8f0;font-size:0.76rem;overflow-x:auto;">${appsScriptSnippet()}</pre>
        </div>
      `;
    } catch (err) {
      body.innerHTML = `<div style="padding:20px;color:#ef4444;">Erro ao carregar auditoria: ${err.message}</div>`;
    }
  }

  window.openPricingAuditModal = function () {
    const modal = document.getElementById('pricingAuditModal');
    if (!modal) return;
    if (modal.parentElement !== document.body) document.body.appendChild(modal);
    modal.style.display = 'flex';
    modal.classList.add('show');
    loadPricingAudit();
  };

  window.closePricingAuditModal = function () {
    const modal = document.getElementById('pricingAuditModal');
    if (!modal) return;
    modal.style.display = 'none';
    modal.classList.remove('show');
  };

  window.togglePricingAppsScript = function () {
    const box = document.getElementById('pricingAppsScriptBox');
    if (box) box.style.display = box.style.display === 'none' ? 'block' : 'none';
  };

  window.runPricingSheetSync = async function (channel) {
    const btn = document.getElementById('btnSyncPricingSheetNow');
    if (btn) {
      btn.disabled = true;
      btn.textContent = '⏳ Sincronizando...';
    }
    try {
      const csrf = document.querySelector('input[name="csrf_token"]')?.value || '';
      const res = await fetch('/api/admin/pricing-sheet/sync', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrf },
        body: JSON.stringify({ channel: channel || 'all' }),
      });
      const data = await res.json();
      if (!data.ok) throw new Error(data.error || 'Falha na sincronização');
      await loadPricingAudit();
    } catch (err) {
      alert('Erro ao sincronizar planilha: ' + err.message);
    } finally {
      if (btn) {
        btn.disabled = false;
        btn.textContent = '⚡ Sincronizar Planilha Agora';
      }
    }
  };

  window.toggleChannelPriceLock = async function (channel, locked) {
    try {
      const csrf = document.querySelector('input[name="csrf_token"]')?.value || '';
      const res = await fetch('/api/admin/pricing-sheet/locks', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrf },
        body: JSON.stringify({ channel, locked: Boolean(locked) }),
      });
      const data = await res.json();
      if (!data.ok) throw new Error(data.error || 'Sem permissão');
      if (window.CURRENT_CHANNEL === channel) {
        window.CHANNEL_PRICE_LOCKED = Boolean(data.locked);
        const btn = document.getElementById('btnHeaderPriceLock');
        const txt = document.getElementById('headerPriceLockText');
        if (txt) txt.textContent = data.locked ? '🔒 Trava Preço: ATIVA' : '🔓 Trava Preço: LIVRE';
        if (btn) {
          btn.style.color = data.locked ? '#f59e0b' : '#10b981';
          btn.style.borderColor = data.locked ? 'rgba(245, 158, 11, 0.45)' : 'rgba(16, 185, 129, 0.45)';
          btn.style.background = data.locked ? 'rgba(245, 158, 11, 0.12)' : 'rgba(16, 185, 129, 0.12)';
        }
        applyPriceInputLockUI();
      }
      const modal = document.getElementById('pricingAuditModal');
      if (modal && modal.style.display === 'flex') await loadPricingAudit();
    } catch (err) {
      alert('Erro ao alternar trava: ' + err.message);
    }
  };

  window.toggleHeaderChannelLock = function () {
    if (!window.CURRENT_CHANNEL) return;
    window.toggleChannelPriceLock(window.CURRENT_CHANNEL, !window.CHANNEL_PRICE_LOCKED);
  };

  function styleLockPill(btn, mode, isSynced) {
    if (!btn) return;
    btn.dataset.lockMode = mode;
    const syncedFlag = typeof isSynced === 'boolean' ? isSynced : (btn.dataset.sheetSynced === '1');
    if (typeof isSynced === 'boolean') btn.dataset.sheetSynced = isSynced ? '1' : '0';
    if (mode === 'locked') {
      btn.textContent = '🔒 Travado';
      btn.style.borderColor = 'rgba(245,158,11,0.45)';
      btn.style.background = 'rgba(245,158,11,0.14)';
      btn.style.color = '#d97706';
    } else if (mode === 'unlocked') {
      btn.textContent = '🔓 Livre';
      btn.style.borderColor = 'rgba(16,185,129,0.45)';
      btn.style.background = 'rgba(16,185,129,0.14)';
      btn.style.color = '#059669';
    } else {
      btn.textContent = syncedFlag ? '🔗 Link Planilha' : '🔓 Sem vínculo';
      btn.style.borderColor = 'var(--line)';
      btn.style.background = 'var(--panel2)';
      btn.style.color = 'var(--muted)';
    }
  }

  window.cycleItemPriceLock = async function (channel, itemId, btn) {
    const cur = (btn?.dataset?.lockMode || (window.ITEM_LOCK_MODES && window.ITEM_LOCK_MODES[String(itemId)]) || 'inherit');
    const next = cur === 'inherit' ? 'unlocked' : (cur === 'unlocked' ? 'locked' : 'inherit');
    try {
      const csrf = document.querySelector('input[name="csrf_token"]')?.value || '';
      const res = await fetch('/api/admin/pricing-sheet/item-lock', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrf },
        body: JSON.stringify({ channel, item_id: itemId, mode: next }),
      });
      const data = await res.json();
      if (!data.ok) throw new Error(data.error || 'Sem permissão');
      window.ITEM_LOCK_MODES = window.ITEM_LOCK_MODES || {};
      window.ITEM_LOCK_MODES[String(itemId)] = data.mode;
      document.querySelectorAll(`button[onclick*="cycleItemPriceLock"][onclick*="${itemId}"]`).forEach((el) => styleLockPill(el, data.mode));
      styleLockPill(btn, data.mode);
      applyPriceInputLockUI();
    } catch (err) {
      alert('Erro ao alternar trava individual: ' + err.message);
    }
  };

  function getActiveModalItemId() {
    const oId = document.getElementById('outlet_form_id')?.value;
    if (oId) return String(oId);
    const aName = document.querySelector('input[x-model="form.name"]')?.value;
    if (aName && Array.isArray(window.ATACADO_ITEMS_LIST)) {
      const found = window.ATACADO_ITEMS_LIST.find((x) => (x.name || '').toUpperCase() === aName.trim().toUpperCase());
      if (found) return String(found.id);
    }
    return '';
  }

  function applyPriceInputLockUI() {
    const synced = Array.isArray(window.SYNCED_SHEET_MODELS) ? window.SYNCED_SHEET_MODELS.map((s) => s.toUpperCase()) : [];
    const nameEl = document.getElementById('outlet_form_name') || document.querySelector('#atacadoModal input[name="name"], input[x-model="form.name"]');
    const modelName = (nameEl?.value || '').trim().toUpperCase();
    const itemId = getActiveModalItemId();
    const itemMode = (itemId && window.ITEM_LOCK_MODES && window.ITEM_LOCK_MODES[itemId]) || 'inherit';

    let shouldLock = false;
    if (itemMode === 'locked') shouldLock = true;
    else if (itemMode === 'unlocked') shouldLock = false;
    else shouldLock = Boolean(window.CHANNEL_PRICE_LOCKED) && Boolean(modelName) && synced.includes(modelName);

    const ids = ['outlet_form_price_outlet', 'outlet_form_installment_12', 'outlet_form_installment_18'];
    ids.forEach((id) => {
      const el = document.getElementById(id);
      if (!el) return;
      el.readOnly = shouldLock;
      el.style.opacity = shouldLock ? '0.65' : '1';
      el.title = shouldLock ? '🔒 Preço protegido pela trava (clique na pílula individual para liberar)' : '';
    });
    document.querySelectorAll('input[x-model="form.price_outlet"], input[x-model="form.price_atacado_plus"], input[x-model="form.installment_12"], input[x-model="form.installment_18"]').forEach((el) => {
      el.readOnly = shouldLock;
      el.style.opacity = shouldLock ? '0.65' : '1';
      el.title = shouldLock ? '🔒 Preço protegido pela trava (clique na pílula individual para liberar)' : '';
    });

    // Renderizar pílula individual dentro do modal de edição do Outlet (se permitido)
    const priceInput = document.getElementById('outlet_form_price_outlet');
    if (priceInput && window.CAN_MANAGE_PRICING_LOCKS && itemId) {
      let badge = document.getElementById('modalItemPriceLockBtn');
      if (!badge) {
        badge = document.createElement('button');
        badge.type = 'button';
        badge.id = 'modalItemPriceLockBtn';
        badge.style.cssText = 'margin-top:4px;min-height:0;height:auto;line-height:1.15;padding:2px 8px;border-radius:999px;font-size:0.68rem;font-weight:700;cursor:pointer;border:1px solid var(--line);display:inline-flex;align-items:center;gap:4px;';
        priceInput.parentElement.appendChild(badge);
      }
      badge.onclick = () => window.cycleItemPriceLock(window.CURRENT_CHANNEL || 'outlet', Number(itemId), badge);
      styleLockPill(badge, itemMode, Boolean(modelName) && synced.includes(modelName));
    }
  }

  document.addEventListener('click', () => setTimeout(applyPriceInputLockUI, 60));
})();

/**
 * M-One Workshop Schedule Controller (static/js/workshop-schedule.js)
 * Agenda de Montagens, Cotas Diárias/Semanais, Níveis de Acesso e Modo TV.
 */

function workshopScheduleApp(rootEl) {
  const isManager = rootEl?.dataset?.isManager === "true";
  const workshopLevel = rootEl?.dataset?.workshopLevel || "seller";
  const canPhotoCheck = rootEl?.dataset?.canPhotoCheck === "true";
  const initialTvToken = rootEl?.dataset?.tvToken || "";

  return {
    isManager,
    workshopLevel,
    canPhotoCheck,
    tvToken: initialTvToken,
    loading: false,
    saving: false,
    activeTab: workshopLevel === "mechanic" ? "calendar" : "list",
    weekRef: "",
    week: { week_start: "", week_end: "", prev_week: "", next_week: "", label: "", days: [] },
    kpis: {
      assemblies_today: 0,
      daily_assemblies_quota: 6,
      revisions_today: 0,
      daily_revisions_quota: 2,
      assemblies_week: 0,
      assemblies_quota: 30,
      revisions_week: 0,
      revisions_quota: 10,
      in_progress_count: 0,
      pending_deliveries: 0,
      overdue_count: 0,
      completed_week: 0,
    },
    employees: [],
    activeEmployees: [],
    employeeLoad: [],
    bySeller: [],
    accessRules: [],
    items: [],
    allWeekItems: [],
    overflowAlerts: [],
    hints: { models: [], recent_orders: [], chassis_list: [] },
    filters: { search: "", status: "", service_type: "", employee_id: "" },
    toast: { show: false, message: "", type: "success" },

    showScheduleModal: false,
    editingScheduleId: null,
    summaryModal: { show: false, data: null },
    scheduleForm: {
      service_type: "montagem",
      customer_name: "",
      customer_phone: "",
      order_number: "",
      vehicle_model: "",
      chassis: "",
      employee_id: "",
      scheduled_assembly_date: "",
      scheduled_delivery_date: "",
      status: "agendada",
      notes: "",
    },

    showEmployeeModal: false,
    editingEmployeeId: null,
    employeeForm: {
      name: "",
      role_label: "Mecânico",
      quota_period: "daily",
      daily_assembly_quota: 3,
      daily_revision_quota: 1,
      weekly_assembly_quota: 15,
      weekly_revision_quota: 5,
      is_active: true,
    },

    async init() {
      window.addEventListener("workshop-photo-check-updated", () => this.loadDashboard());
      const tasks = [this.loadDashboard(), this.loadHints()];
      if (this.isManager) tasks.push(this.loadAccessRules());
      await Promise.all(tasks);
    },
    openPhotoCheck(item) { window.dispatchEvent(new CustomEvent("open-workshop-photo-check", { detail: { item } })); },

    notify(message, type = "success") {
      this.toast = { show: true, message, type };
      setTimeout(() => {
        this.toast.show = false;
      }, 3500);
    },

    tvUrl() {
      return `${window.location.origin}/oficina/tv?token=${encodeURIComponent(this.tvToken)}`;
    },

    async copyTvUrl() {
      try {
        await navigator.clipboard.writeText(this.tvUrl());
        this.notify("Link do Painel Modo TV copiado!");
      } catch (e) {
        this.notify("Copie manualmente o link exibido.", "error");
      }
    },

    async rotateTvToken() {
      if (!confirm("Gerar um novo link para o Modo TV? O link antigo deixará de funcionar.")) return;
      try {
        const resp = await fetch("/api/agenda-montagens/tv-token/rotate", { method: "POST" });
        const data = await resp.json();
        if (data.status === "success") {
          this.tvToken = data.tv_token;
          this.notify("Novo link do Modo TV gerado!");
        }
      } catch (e) {
        this.notify("Erro ao gerar novo token.", "error");
      }
    },

    async loadHints() {
      try {
        const resp = await fetch("/api/agenda-montagens/hints");
        const data = await resp.json();
        if (data.status === "success") {
          this.hints = {
            models: data.models || [],
            recent_orders: data.recent_orders || [],
            chassis_list: data.chassis_list || [],
          };
        }
      } catch (e) {
        console.debug("Hints fallback:", e);
      }
    },

    async loadAccessRules() {
      try {
        const resp = await fetch("/api/agenda-montagens/access-rules");
        const data = await resp.json();
        if (data.status === "success") {
          this.accessRules = data.rules || [];
        }
      } catch (e) {
        console.debug("Access rules fallback:", e);
      }
    },

    async updateAccessRule(username, accessLevel) {
      try {
        const resp = await fetch("/api/agenda-montagens/access-rules", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ username, access_level: accessLevel }),
        });
        const data = await resp.json();
        if (data.status !== "success") {
          this.notify(data.message || "Erro ao alterar nível.", "error");
          return;
        }
        this.notify(`Nível de @${username} atualizado!`);
      } catch (e) {
        this.notify("Erro ao salvar nível de acesso.", "error");
      }
    },

    async loadDashboard() {
      this.loading = true;
      try {
        const params = new URLSearchParams();
        if (this.weekRef) params.set("week", this.weekRef);
        if (this.filters.status) params.set("status", this.filters.status);
        if (this.filters.service_type) params.set("service_type", this.filters.service_type);
        if (this.filters.employee_id) params.set("employee_id", this.filters.employee_id);
        if (this.filters.search.trim()) params.set("search", this.filters.search.trim());

        const resp = await fetch(`/api/agenda-montagens?${params.toString()}`);
        const data = await resp.json();
        if (data.status !== "success") {
          this.notify(data.message || "Falha ao carregar agenda.", "error");
          return;
        }
        this.week = data.week || this.week;
        this.kpis = data.kpis || this.kpis;
        this.employees = data.employees || [];
        this.activeEmployees = data.active_employees || [];
        this.employeeLoad = data.employee_load || [];
        this.bySeller = data.by_seller || [];
        this.items = data.items || [];
        this.allWeekItems = data.all_week_items || [];
        this.overflowAlerts = data.overflow_alerts || [];
        const wsBadge = document.getElementById("workshopOverflowSidebarBadge");
        if (wsBadge) {
          if (this.overflowAlerts.length > 0) {
            wsBadge.textContent = this.overflowAlerts.length;
            wsBadge.style.display = "inline-flex";
          } else {
            wsBadge.style.display = "none";
          }
        }
      } catch (e) {
        this.notify("Erro de conexão ao carregar agenda.", "error");
      } finally {
        this.loading = false;
      }
    },

    goToWeek(ref) {
      this.weekRef = ref || "";
      this.loadDashboard();
    },

    async moderateOverflow(itemId, action) {
      try {
        const resp = await fetch(`/api/agenda-montagens/${itemId}/moderate-overflow`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ action }),
        });
        const data = await resp.json();
        if (data.status !== "success") {
          this.notify(data.message || "Erro ao moderar estouro.", "error");
          return;
        }
        this.notify(action === "approve_overflow" ? "Marcado como Cota Excedente!" : "Reagendado para a próxima semana!");
        try { sessionStorage.removeItem("mone_workshop_overflow_cache"); } catch (e) {}
        await this.loadDashboard();
      } catch (e) {
        this.notify("Erro ao moderar estouro.", "error");
      }
    },

    applyOrderHint(orderNumber) {
      const match = this.hints.recent_orders.find((o) => o.order_number === orderNumber);
      if (match) {
        if (match.customer && !this.scheduleForm.customer_name) this.scheduleForm.customer_name = match.customer;
        if (match.vehicle_model && !this.scheduleForm.vehicle_model) this.scheduleForm.vehicle_model = match.vehicle_model;
      }
    },

    openNewScheduleModal(prefillDate = "", prefillEmployeeId = "") {
      if (this.workshopLevel === "viewer") {
        this.notify("Seu acesso na oficina é somente consulta.", "error");
        return;
      }
      const today = new Date().toISOString().slice(0, 10);
      const baseDate = prefillDate || today;
      this.editingScheduleId = null;
      this.scheduleForm = {
        service_type: "montagem",
        customer_name: "",
        customer_phone: "",
        order_number: "",
        vehicle_model: "",
        chassis: "",
        employee_id: prefillEmployeeId ? String(prefillEmployeeId) : "",
        scheduled_assembly_date: baseDate,
        scheduled_delivery_date: baseDate,
        status: "agendada",
        notes: "",
      };
      this.showScheduleModal = true;
    },

    openEditScheduleModal(item) {
      if (!item.can_edit) {
        this.notify(
          this.workshopLevel === "viewer" ? "Acesso somente consulta." : "Você só pode editar seus próprios agendamentos.",
          "error"
        );
        return;
      }
      this.editingScheduleId = item.id;
      this.scheduleForm = {
        service_type: item.service_type || "montagem",
        customer_name: item.customer_name || "",
        customer_phone: item.customer_phone || "",
        order_number: item.order_number || "",
        vehicle_model: item.vehicle_model || "",
        chassis: item.chassis || "",
        employee_id: item.employee_id ? String(item.employee_id) : "",
        scheduled_assembly_date: (item.scheduled_assembly_date || "").slice(0, 10),
        scheduled_delivery_date: (item.scheduled_delivery_date || "").slice(0, 10),
        status: item.status || "agendada",
        notes: item.notes || "",
      };
      this.showScheduleModal = true;
    },

    closeScheduleModal() {
      this.showScheduleModal = false;
    },

    isFakeOrMissingChassis(val) {
      const alnum = (val || "").trim().toUpperCase().replace(/[^A-Z0-9]/g, "");
      if (!alnum || !/[1-9]/.test(alnum)) return true;
      return alnum.length >= 2 && new Set(alnum).size === 1;
    },

    async saveSchedule() {
      const isMaintenance = this.scheduleForm.service_type === "manutencao";
      if (
        !this.scheduleForm.customer_name.trim() ||
        !this.scheduleForm.vehicle_model.trim() ||
        !this.scheduleForm.order_number.trim() ||
        (!isMaintenance && this.isFakeOrMissingChassis(this.scheduleForm.chassis)) ||
        !this.scheduleForm.scheduled_assembly_date ||
        !this.scheduleForm.scheduled_delivery_date
      ) {
        this.notify(
          isMaintenance
            ? "Cliente, modelo, Nº do Pedido e datas são obrigatórios."
            : "Cliente, modelo, Nº do Pedido, Chassi válido (não use 000000) e datas são obrigatórios.",
          "error"
        );
        return;
      }

      this.saving = true;
      try {
        const isEdit = Boolean(this.editingScheduleId);
        const url = isEdit ? `/api/agenda-montagens/${this.editingScheduleId}` : "/api/agenda-montagens";
        const resp = await fetch(url, {
          method: isEdit ? "PATCH" : "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(this.scheduleForm),
        });
        const data = await resp.json();
        if (data.status !== "success") {
          this.notify(data.message || "Erro ao salvar agendamento.", "error");
          return;
        }
        this.showScheduleModal = false;
        await this.loadDashboard();
        if (window.WorkshopSummaryHelper && data.item) {
          this.summaryModal = { show: true, data: window.WorkshopSummaryHelper.build(data.item, isEdit ? "Agendamento Atualizado" : "Agendamento Registrado", this.formatDateBr.bind(this), this.serviceLabel.bind(this)) };
        } else {
          this.notify(isEdit ? "Agendamento atualizado!" : "Agendamento criado!");
        }
      } catch (e) {
        this.notify("Falha de rede ao salvar agendamento.", "error");
      } finally {
        this.saving = false;
      }
    },

    async quickUpdateStatus(item, newStatus) {
      try {
        const resp = await fetch(`/api/agenda-montagens/${item.id}`, {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ status: newStatus }),
        });
        const data = await resp.json();
        if (data.status !== "success") {
          this.notify(data.message || "Sem permissão para alterar.", "error");
          return;
        }
        await this.loadDashboard();
        if (newStatus === "concluida" && window.WorkshopSummaryHelper && data.item) {
          this.summaryModal = { show: true, data: window.WorkshopSummaryHelper.build(data.item, "Serviço Concluído", this.formatDateBr.bind(this), this.serviceLabel.bind(this)) };
        } else {
          this.notify(`Status alterado para ${this.statusLabel(newStatus)}.`);
        }
      } catch (e) {
        this.notify("Erro ao atualizar status.", "error");
      }
    },

    async deleteScheduleItem(item) {
      if (!confirm(`Excluir agendamento de ${item.customer_name} (${item.vehicle_model})?`)) return;
      try {
        const resp = await fetch(`/api/agenda-montagens/${item.id}`, { method: "DELETE" });
        const data = await resp.json();
        if (data.status !== "success") {
          this.notify(data.message || "Erro ao excluir.", "error");
          return;
        }
        this.notify("Agendamento excluído.");
        await this.loadDashboard();
      } catch (e) {
        this.notify("Erro ao excluir agendamento.", "error");
      }
    },

    openNewEmployeeModal() {
      this.editingEmployeeId = null;
      this.employeeForm = {
        name: "",
        role_label: "Mecânico",
        quota_period: "daily",
        daily_assembly_quota: 3,
        daily_revision_quota: 1,
        weekly_assembly_quota: 15,
        weekly_revision_quota: 5,
        is_active: true,
      };
      this.showEmployeeModal = true;
    },

    openEditEmployeeModal(emp) {
      this.editingEmployeeId = emp.id;
      this.employeeForm = {
        name: emp.name || "",
        role_label: emp.role_label || "Mecânico",
        quota_period: emp.quota_period || "daily",
        daily_assembly_quota: Number(emp.daily_assembly_quota || 0),
        daily_revision_quota: Number(emp.daily_revision_quota || 0),
        weekly_assembly_quota: Number(emp.weekly_assembly_quota || 0),
        weekly_revision_quota: Number(emp.weekly_revision_quota || 0),
        is_active: Boolean(emp.is_active),
      };
      this.showEmployeeModal = true;
    },

    closeEmployeeModal() {
      this.showEmployeeModal = false;
    },

    async saveEmployee() {
      if (!this.employeeForm.name.trim()) {
        this.notify("Informe o nome do funcionário.", "error");
        return;
      }
      this.saving = true;
      try {
        const isEdit = Boolean(this.editingEmployeeId);
        const url = isEdit ? `/api/agenda-montagens/employees/${this.editingEmployeeId}` : "/api/agenda-montagens/employees";
        const resp = await fetch(url, {
          method: isEdit ? "PATCH" : "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(this.employeeForm),
        });
        const data = await resp.json();
        if (data.status !== "success") {
          this.notify(data.message || "Erro ao salvar funcionário.", "error");
          return;
        }
        this.showEmployeeModal = false;
        this.notify(isEdit ? "Cota e dados atualizados!" : "Funcionário cadastrado!");
        await this.loadDashboard();
      } catch (e) {
        this.notify("Erro ao salvar funcionário.", "error");
      } finally {
        this.saving = false;
      }
    },

    async toggleEmployeeActive(emp) {
      try {
        const resp = await fetch(`/api/agenda-montagens/employees/${emp.id}`, {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ is_active: !emp.is_active }),
        });
        const data = await resp.json();
        if (data.status !== "success") {
          this.notify(data.message || "Erro ao atualizar status.", "error");
          return;
        }
        this.notify(emp.is_active ? "Funcionário inativado." : "Funcionário reativado.");
        await this.loadDashboard();
      } catch (e) {
        this.notify("Erro ao atualizar funcionário.", "error");
      }
    },

    itemsForDayAndEmployee(dayIso, empId) {
      return this.allWeekItems.filter((item) => {
        if (item.status === "cancelada") return false;
        if ((item.scheduled_assembly_date || "").slice(0, 10) !== dayIso) return false;
        return empId === null ? !item.employee_id : Number(item.employee_id) === Number(empId);
      });
    },

    formatDateBr(iso) {
      if (!iso || iso.length < 10) return "—";
      const [y, m, d] = iso.slice(0, 10).split("-");
      return `${d}/${m}/${y}`;
    },
    serviceLabel(tp) { return { montagem: "Montagem", revisao: "Revisão", manutencao: "Manutenção" }[tp] || tp; },
    statusLabel(st) { return { agendada: "Agendada", em_montagem: "Em montagem", concluida: "Concluída", atrasada: "Atrasada", cancelada: "Cancelada" }[st] || st; },
    statusBadgeClass(st) {
      return {
        agendada: "background: var(--tone-sky-bg); color: var(--tone-sky); border: 1px solid var(--tone-sky-border);",
        em_montagem: "background: var(--tone-amber-bg); color: var(--tone-amber); border: 1px solid var(--tone-amber-border);",
        concluida: "background: var(--tone-emerald-bg); color: var(--tone-emerald); border: 1px solid var(--tone-emerald-border);",
        atrasada: "background: var(--tone-red-bg); color: var(--tone-red); border: 1px solid var(--tone-red-border);",
        cancelada: "background: var(--panel2); color: var(--muted); border: 1px solid var(--line);",
      }[st] || "";
    },
    quotaPercent(used, quota) { return (!quota || quota <= 0) ? (used > 0 ? 100 : 0) : Math.min(100, Math.round((used / quota) * 100)); },
    quotaColor(used, quota) {
      if (!quota || quota <= 0) return "#94a3b8";
      const r = used / quota;
      return r >= 1 ? "#ef4444" : r >= 0.8 ? "#f59e0b" : "#10b981";
    },
  };
}

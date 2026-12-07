/**
 * M-One Workshop Schedule Controller (static/js/workshop-schedule.js)
 * Controlador Alpine.js para Agenda de Montagens, Revisões, Entregas e Cotas por Funcionário.
 */

function workshopScheduleApp(rootEl) {
  const isManager = rootEl?.dataset?.isManager === "true";

  return {
    isManager,
    loading: false,
    saving: false,
    activeTab: "list",
    weekRef: "",
    week: { week_start: "", week_end: "", prev_week: "", next_week: "", label: "", days: [] },
    kpis: {
      assemblies_week: 0,
      assemblies_quota: 26,
      revisions_week: 0,
      revisions_quota: 8,
      in_progress_count: 0,
      pending_deliveries: 0,
      overdue_count: 0,
      completed_week: 0,
    },
    employees: [],
    activeEmployees: [],
    employeeLoad: [],
    bySeller: [],
    items: [],
    allWeekItems: [],
    hints: { models: [], recent_orders: [] },
    filters: {
      search: "",
      status: "",
      service_type: "",
      employee_id: "",
    },
    toast: { show: false, message: "", type: "success" },

    // Modal de Agendamento
    showScheduleModal: false,
    editingScheduleId: null,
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

    // Modal de Funcionário / Cota
    showEmployeeModal: false,
    editingEmployeeId: null,
    employeeForm: {
      name: "",
      role_label: "Mecânico",
      weekly_assembly_quota: 13,
      weekly_revision_quota: 4,
      is_active: true,
    },

    async init() {
      await Promise.all([this.loadDashboard(), this.loadHints()]);
    },

    notify(message, type = "success") {
      this.toast = { show: true, message, type };
      setTimeout(() => {
        this.toast.show = false;
      }, 3500);
    },

    async loadHints() {
      try {
        const resp = await fetch("/api/agenda-montagens/hints");
        const data = await resp.json();
        if (data.status === "success") {
          this.hints = {
            models: data.models || [],
            recent_orders: data.recent_orders || [],
          };
        }
      } catch (e) {
        console.debug("Hints fallback:", e);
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

    applyOrderHint(orderNumber) {
      const match = this.hints.recent_orders.find((o) => o.order_number === orderNumber);
      if (match) {
        if (match.customer && !this.scheduleForm.customer_name) {
          this.scheduleForm.customer_name = match.customer;
        }
        if (match.vehicle_model && !this.scheduleForm.vehicle_model) {
          this.scheduleForm.vehicle_model = match.vehicle_model;
        }
      }
    },

    openNewScheduleModal(prefillDate = "", prefillEmployeeId = "") {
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
        this.notify("Você só pode editar seus próprios agendamentos.", "error");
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

    async saveSchedule() {
      if (
        !this.scheduleForm.customer_name.trim() ||
        !this.scheduleForm.vehicle_model.trim() ||
        !this.scheduleForm.scheduled_assembly_date ||
        !this.scheduleForm.scheduled_delivery_date
      ) {
        this.notify("Preencha cliente, modelo, data de montagem e entrega.", "error");
        return;
      }

      this.saving = true;
      try {
        const isEdit = Boolean(this.editingScheduleId);
        const url = isEdit
          ? `/api/agenda-montagens/${this.editingScheduleId}`
          : "/api/agenda-montagens";
        const method = isEdit ? "PATCH" : "POST";

        const resp = await fetch(url, {
          method,
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(this.scheduleForm),
        });
        const data = await resp.json();
        if (data.status !== "success") {
          this.notify(data.message || "Erro ao salvar agendamento.", "error");
          return;
        }
        this.showScheduleModal = false;
        this.notify(isEdit ? "Agendamento atualizado!" : "Agendamento criado!");
        await this.loadDashboard();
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
        this.notify(`Status alterado para ${this.statusLabel(newStatus)}.`);
        await this.loadDashboard();
      } catch (e) {
        this.notify("Erro ao atualizar status.", "error");
      }
    },

    async deleteScheduleItem(item) {
      if (!confirm(`Excluir agendamento de ${item.customer_name} (${item.vehicle_model})?`)) {
        return;
      }
      try {
        const resp = await fetch(`/api/agenda-montagens/${item.id}`, {
          method: "DELETE",
        });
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

    // Gestão de Funcionários & Cotas
    openNewEmployeeModal() {
      this.editingEmployeeId = null;
      this.employeeForm = {
        name: "",
        role_label: "Mecânico",
        weekly_assembly_quota: 13,
        weekly_revision_quota: 4,
        is_active: true,
      };
      this.showEmployeeModal = true;
    },

    openEditEmployeeModal(emp) {
      this.editingEmployeeId = emp.id;
      this.employeeForm = {
        name: emp.name || "",
        role_label: emp.role_label || "Mecânico",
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
        const url = isEdit
          ? `/api/agenda-montagens/employees/${this.editingEmployeeId}`
          : "/api/agenda-montagens/employees";
        const method = isEdit ? "PATCH" : "POST";

        const resp = await fetch(url, {
          method,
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
        const matchDate = (item.scheduled_assembly_date || "").slice(0, 10) === dayIso;
        if (!matchDate) return false;
        if (empId === null) return !item.employee_id;
        return Number(item.employee_id) === Number(empId);
      });
    },

    formatDateBr(iso) {
      if (!iso || iso.length < 10) return "—";
      const [y, m, d] = iso.slice(0, 10).split("-");
      return `${d}/${m}/${y}`;
    },

    serviceLabel(tp) {
      return { montagem: "Montagem", revisao: "Revisão", manutencao: "Manutenção" }[tp] || tp;
    },

    statusLabel(st) {
      return (
        {
          agendada: "Agendada",
          em_montagem: "Em montagem",
          concluida: "Concluída",
          atrasada: "Atrasada",
          cancelada: "Cancelada",
        }[st] || st
      );
    },

    statusBadgeClass(st) {
      return (
        {
          agendada: "background: rgba(59,130,246,0.16); color: #60a5fa; border: 1px solid rgba(59,130,246,0.35);",
          em_montagem: "background: rgba(245,158,11,0.16); color: #fbbf24; border: 1px solid rgba(245,158,11,0.35);",
          concluida: "background: rgba(16,185,129,0.16); color: #34d399; border: 1px solid rgba(16,185,129,0.35);",
          atrasada: "background: rgba(239,68,68,0.18); color: #f87171; border: 1px solid rgba(239,68,68,0.4);",
          cancelada: "background: rgba(148,163,184,0.15); color: #94a3b8; border: 1px solid rgba(148,163,184,0.3);",
        }[st] || ""
      );
    },

    quotaPercent(used, quota) {
      if (!quota || quota <= 0) return used > 0 ? 100 : 0;
      return Math.min(100, Math.round((used / quota) * 100));
    },

    quotaColor(used, quota) {
      if (!quota || quota <= 0) return "#94a3b8";
      const ratio = used / quota;
      if (ratio >= 1) return "#ef4444";
      if (ratio >= 0.8) return "#f59e0b";
      return "#10b981";
    },
  };
}

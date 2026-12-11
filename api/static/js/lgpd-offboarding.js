/**
 * M-One LGPD Offboarding Controller (static/js/lgpd-offboarding.js)
 * Gerencia o wizard de desligamento assistido, PII Scan, Relatório Situacional e histórico LGPD.
 */
function lgpdOffboardingApp() {
  return {
    showOffboardModal: false,
    showReportModal: false,
    showHistoryModal: false,
    loadingPreview: false,
    executing: false,
    loadingHistory: false,
    errorMsg: "",
    targetUid: null,
    preview: null,
    transferToUid: "",
    reason: "Desligamento",
    activeReport: null,
    historyReports: [],

    init() {
      window.addEventListener("open-lgpd-offboarding", (e) => {
        if (e.detail && e.detail.uid) this.openWizard(e.detail.uid);
      });
      window.addEventListener("open-lgpd-history", () => {
        this.openHistory();
      });
    },

    async openWizard(uid) {
      this.targetUid = uid;
      this.preview = null;
      this.transferToUid = "";
      this.reason = "Desligamento";
      this.errorMsg = "";
      this.showOffboardModal = true;
      this.loadingPreview = true;
      try {
        const resp = await fetch(`/api/users/${uid}/offboarding/preview`);
        const data = await resp.json();
        if (data.status !== "success") {
          this.errorMsg = data.message || "Falha ao executar varredura LGPD.";
          return;
        }
        this.preview = data;
      } catch (err) {
        this.errorMsg = "Erro de conexão ao consultar varredura LGPD.";
      } finally {
        this.loadingPreview = false;
      }
    },

    async executeOffboarding() {
      if (!this.targetUid || this.executing) return;
      this.executing = true;
      this.errorMsg = "";
      try {
        const resp = await fetch(`/api/users/${this.targetUid}/offboarding/execute`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            transfer_to_user_id: this.transferToUid || null,
            reason: this.reason || "Desligamento",
          }),
        });
        const data = await resp.json();
        if (data.status !== "success") {
          this.errorMsg = data.message || "Falha ao executar desligamento.";
          return;
        }
        this.showOffboardModal = false;
        this.activeReport = data.report;
        this.showReportModal = true;
      } catch (err) {
        this.errorMsg = "Erro de rede ao executar desligamento LGPD.";
      } finally {
        this.executing = false;
      }
    },

    async openHistory() {
      this.showHistoryModal = true;
      this.loadingHistory = true;
      try {
        const resp = await fetch("/api/users/offboarding/history");
        const data = await resp.json();
        if (data.status === "success") {
          this.historyReports = data.reports || [];
        }
      } catch (err) {
        this.historyReports = [];
      } finally {
        this.loadingHistory = false;
      }
    },

    viewReport(rep) {
      this.showHistoryModal = false;
      this.activeReport = rep;
      this.showReportModal = true;
    },

    downloadJson() {
      if (!this.activeReport) return;
      const blob = new Blob([JSON.stringify(this.activeReport, null, 2)], { type: "application/json" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `relatorio-lgpd-desligamento-${this.activeReport.id || "draft"}.json`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
    },

    printReport() {
      window.print();
    },

    closeReportAndRefresh() {
      this.showReportModal = false;
      window.location.reload();
    },

    nonZeroLinks(links) {
      if (!links) return [];
      return Object.entries(links).filter(([, cnt]) => Number(cnt) > 0);
    },
  };
}

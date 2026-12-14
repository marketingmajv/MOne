/**
 * M-One Workshop Photo Check Controller (static/js/workshop-photo-check.js)
 * Gerencia o modal do Checklist Fotográfico obrigatório (7 ângulos) com fotos-guia de referência.
 */
function workshopPhotoCheckApp(rootEl) {
  const workshopLevel = rootEl?.dataset?.workshopLevel || "seller";
  return {
    workshopLevel,
    showModal: false,
    loading: false,
    uploadingSlot: "",
    completing: false,
    errorMsg: "",
    zoomRefUrl: "",
    zoomLabel: "",
    item: null,
    detail: { slots: [], uploaded_count: 0, required_count: 7, is_complete: false },

    init() {
      window.addEventListener("open-workshop-photo-check", (e) => {
        if (e.detail && e.detail.item) this.open(e.detail.item);
      });
    },

    async open(item) {
      this.item = item;
      this.errorMsg = "";
      this.showModal = true;
      this.loading = true;
      try {
        const resp = await fetch(`/api/agenda-montagens/${item.id}/photos`);
        const data = await resp.json();
        if (data.status !== "success") {
          this.errorMsg = data.message || "Falha ao carregar fotos.";
          return;
        }
        this.detail = data;
      } catch (err) {
        this.errorMsg = "Erro de conexão ao carregar checklist.";
      } finally {
        this.loading = false;
      }
    },

    async uploadSlot(slotKey, event) {
      const file = event.target.files && event.target.files[0];
      if (!file || !this.item) return;
      this.uploadingSlot = slotKey;
      this.errorMsg = "";
      try {
        const fd = new FormData();
        fd.append("photo", file);
        const resp = await fetch(`/api/agenda-montagens/${this.item.id}/photos/${slotKey}`, {
          method: "POST",
          body: fd,
        });
        const data = await resp.json();
        if (data.status !== "success") {
          this.errorMsg = data.message || "Falha ao enviar foto.";
          return;
        }
        this.detail = data;
        window.dispatchEvent(new CustomEvent("workshop-photo-check-updated"));
      } catch (err) {
        this.errorMsg = "Erro de rede ao enviar foto.";
      } finally {
        this.uploadingSlot = "";
        event.target.value = "";
      }
    },

    async removeSlot(slotKey) {
      if (!this.item || !confirm("Remover esta foto do checklist?")) return;
      this.errorMsg = "";
      try {
        const resp = await fetch(`/api/agenda-montagens/${this.item.id}/photos/${slotKey}`, { method: "DELETE" });
        const data = await resp.json();
        if (data.status !== "success") {
          this.errorMsg = data.message || "Erro ao remover foto.";
          return;
        }
        this.detail = data;
        window.dispatchEvent(new CustomEvent("workshop-photo-check-updated"));
      } catch (err) {
        this.errorMsg = "Erro ao remover foto.";
      }
    },

    async completeCheck(forceWithoutPhotos = false) {
      if (!this.item || this.completing) return;
      if (forceWithoutPhotos && !confirm("Concluir excepcionalmente sem todas as 7 fotos?")) return;
      this.completing = true;
      this.errorMsg = "";
      try {
        const resp = await fetch(`/api/agenda-montagens/${this.item.id}/complete-check`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ force_without_photos: forceWithoutPhotos }),
        });
        const data = await resp.json();
        if (data.status !== "success") {
          this.errorMsg = data.message || "Não foi possível concluir o check.";
          return;
        }
        this.showModal = false;
        window.dispatchEvent(new CustomEvent("workshop-photo-check-updated"));
      } catch (err) {
        this.errorMsg = "Erro de conexão ao concluir check.";
      } finally {
        this.completing = false;
      }
    },
  };
}

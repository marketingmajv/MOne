/**
 * M-One Workshop Schedule Summary Helper (static/js/workshop-schedule-summary.js)
 * Monta o resumo Pico-Fim pós-agendamento/conclusão e copia para WhatsApp.
 */
window.WorkshopSummaryHelper = {
  build(item, actionLabel, formatDateBr, serviceLabel) {
    if (!item) return null;
    const alerts = (item.registration_alerts || []).map((a) => a.replace(/^Sem\s+/, ""));
    const alertsText = alerts.length ? "Falta: " + alerts.join(", ") : "";
    const chassisTxt = item.chassis ? item.chassis : "Não informado";
    const lines = [
      `✅ *${actionLabel}*`,
      `• *Serviço:* ${serviceLabel(item.service_type)}`,
      `• *Cliente:* ${item.customer_name || "—"}`,
      `• *Pedido:* ${item.order_number || "—"}`,
      `• *Veículo:* ${item.vehicle_model || "—"}`,
      `• *Chassi:* ${chassisTxt}`,
      `• *Montagem:* ${formatDateBr(item.scheduled_assembly_date)} | *Entrega:* ${formatDateBr(item.scheduled_delivery_date)}`,
      `• *Mecânico:* ${item.employee_name || "A definir"}`,
    ];
    if (alertsText) lines.push(`⚠️ *Pendência:* ${alertsText}`);
    return {
      actionLabel,
      serviceLabel: serviceLabel(item.service_type),
      customer_name: item.customer_name || "—",
      order_number: item.order_number || "—",
      vehicle_model: item.vehicle_model || "—",
      chassis: item.chassis || "—",
      employee_name: item.employee_name || "A definir",
      assembly_date: formatDateBr(item.scheduled_assembly_date),
      delivery_date: formatDateBr(item.scheduled_delivery_date),
      alertsText,
      whatsappText: lines.join("\n"),
    };
  },

  async copyText(text, notifyFn) {
    if (!text) return;
    try {
      await navigator.clipboard.writeText(text);
      notifyFn("Resumo copiado para o WhatsApp!");
    } catch (e) {
      const ta = document.createElement("textarea");
      ta.value = text;
      document.body.appendChild(ta);
      ta.select();
      document.execCommand("copy");
      ta.remove();
      notifyFn("Resumo copiado para o WhatsApp!");
    }
  },
};

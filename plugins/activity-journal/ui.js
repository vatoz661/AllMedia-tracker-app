/* Örnek Python Eklentisi UI Modülü (SDK v2) — Üst bara hızlı Günlük butonu ekler */

export function onLoad(sdk) {
  sdk.registerTopbarButton({
    id: "journal_summary",
    icon: "history_edu",
    label: "Günlük",
    title: "Otomatik Aktivite Günlüğü & Hızlı Rapor",
    onClick: async () => {
      const res = await sdk.callRoute("GET", "/summary");
      sdk.showReportModal(res.title || "Aktivite Günlüğü", res.report_html || "");
    },
  });
}

export function onUnload() {
  // SDK otomatik olarak eklenen üst bar butonlarını temizler
}

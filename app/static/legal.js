// Cadre légal : durée de conservation affichée et bouton « Effacer toutes mes données »
// (page des conditions d'utilisation et page « Mes comptes »).
(() => {
  const $ = (s) => document.querySelector(s);

  const btn = $("#erase-btn");
  fetch("/api/terms").then(async (response) => {
    if (response.status === 401 && $("#erase-login")) {
      btn.hidden = true;
      $("#erase-login").hidden = false;
      return;
    }
    if (!response.ok) return;
    const terms = await response.json();
    const days = $("#history-days");
    if (days) days.textContent = terms.history_days;
    const retention = $("#history-retention");
    if (retention) retention.textContent = `au bout de ${terms.history_days} jours`;
    if (btn) btn.disabled = false;
  }).catch(() => {});

  if (!btn) return;
  btn.addEventListener("click", async () => {
    if (!confirm("Effacer l'historique, le contact Wikimedia, les clés, la session Google et l'analyse en cours de ce navigateur ?")) return;
    btn.disabled = true;
    try {
      const r = await fetch("/api/me", { method: "DELETE" });
      if (!r.ok) throw new Error();
      // ce que l'interface garde dans le navigateur
      for (const k of Object.keys(localStorage)) {
        if (k.startsWith("pandite-") || k === "google-banner") localStorage.removeItem(k);
      }
      $("#erase-done").hidden = false;
      setTimeout(() => location.reload(), 1200);
    } catch {
      btn.disabled = false;
      alert("L'effacement a échoué : le serveur est-il joignable ?");
    }
  });
})();

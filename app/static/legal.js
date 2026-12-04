// Cadre légal : durée de conservation affichée et bouton « Effacer toutes mes données »
// (page des conditions d'utilisation et page « Mes comptes »).
(() => {
  const $ = (s) => document.querySelector(s);

  fetch("/api/terms").then((r) => r.json()).then((t) => {
    const days = $("#history-days");
    if (days && t.history_days) days.textContent = t.history_days;
  }).catch(() => {});

  const btn = $("#erase-btn");
  if (!btn) return;
  btn.addEventListener("click", async () => {
    if (!confirm("Effacer l'historique, les clés, la session Google et l'analyse en cours de ce navigateur ?")) return;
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

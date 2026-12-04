// Thème clair / sombre, mémorisé par navigateur et commun à toutes les pages.
// Chargé dans <head> : le thème est appliqué avant l'affichage (pas de flash de l'autre thème).
(() => {
  const current = () => {
    try { return localStorage.getItem("pandite-theme") || "auto"; } catch { return "auto"; }
  };
  const apply = (mode) => {
    if (mode === "light" || mode === "dark") document.documentElement.setAttribute("data-theme", mode);
    else document.documentElement.removeAttribute("data-theme");
  };
  apply(current());
  document.addEventListener("DOMContentLoaded", () => {
    document.getElementById("theme-btn")?.addEventListener("click", () => {
      const sysDark = matchMedia("(prefers-color-scheme: dark)").matches;
      const now = current() === "auto" ? (sysDark ? "dark" : "light") : current();
      const next = now === "dark" ? "light" : "dark";
      try { localStorage.setItem("pandite-theme", next); } catch {}
      apply(next);
    });
  });
})();

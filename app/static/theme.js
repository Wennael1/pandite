// Le thème est appliqué avant le premier affichage.
(() => {
  const root = document.documentElement;
  let mode = "dark";
  try { if (localStorage.getItem("pandite-theme") === "light") mode = "light"; } catch {}
  root.dataset.theme = mode;

  document.addEventListener("DOMContentLoaded", () => {
    const button = document.getElementById("theme-btn");
    if (!button) return;
    const apply = () => {
      root.dataset.theme = mode;
      button.setAttribute("aria-pressed", String(mode === "light"));
    };
    apply();
    button.addEventListener("click", () => {
      mode = mode === "dark" ? "light" : "dark";
      try { localStorage.setItem("pandite-theme", mode); } catch {}
      apply();
    });
  });
})();

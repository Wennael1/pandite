(() => {
  // anciennes adresses (fenêtres de l'écran Enquête) : redirigées vers les écrans qui les remplacent
  const OLD_ANCHORS = { "#historique": "/historique", "#rapport": "/rapport", "#modules": "/modules" };
  const redirectOldAnchor = () => {
    if (location.pathname !== "/" || !OLD_ANCHORS[location.hash]) return false;
    location.replace(OLD_ANCHORS[location.hash]);
    return true;
  };
  if (redirectOldAnchor()) return;
  window.addEventListener("hashchange", redirectOldAnchor); // ancre tapée sur l'écran Enquête déjà ouvert
  const links = [
    ["Enquête", "/", "search", true],
    ["Historique", "/historique", "history", true],
    ["Rapport", "/rapport", "report", true],
    ["Dorks", "/dorks", "code", true],
    ["Outils", "/outils", "tools", true],
    ["Personas", "/personas", "people"],
    ["Image", "/image", "image"],
    ["Modules", "/modules", "modules"],
    ["Mes comptes", "/comptes", "user"],
  ];
  const paths = {
    search: '<circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 4 4"/>',
    history: '<path d="M3 11a9 9 0 1 1 2.7 7M3 5v6h6m3-4v5l3 2"/>',
    report: '<path d="M6 3h8l4 4v14H6zM14 3v5h4M9 12h6m-6 4h6"/>',
    code: '<path d="m8 6-6 6 6 6m8-12 6 6-6 6m-2-15-4 18"/>',
    tools: '<path d="M4 8h16v12H4zM8 8V5h8v3M4 13h16m-10 0v2h4v-2"/>',
    people: '<circle cx="9" cy="8" r="3"/><path d="M3 20v-2a6 6 0 0 1 12 0v2m1-15a3 3 0 0 1 0 6m1 3a5 5 0 0 1 4 5v1"/>',
    image: '<rect x="3" y="4" width="18" height="16" rx="2"/><circle cx="9" cy="9" r="1.5"/><path d="m5 17 4-4 3 3 4-5 5 6"/>',
    modules: '<path d="M4 4h6v6H4zM14 4h6v6h-6zM4 14h6v6H4zM14 14h6v6h-6z"/>',
    user: '<circle cx="12" cy="8" r="4"/><path d="M5 21v-2a7 7 0 0 1 14 0v2"/>',
    shield: '<path d="M12 3 4 6v5c0 5 3 8 8 10 5-2 8-5 8-10V6z"/>',
    theme: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1 1m12 12 1 1M5 19l1-1M18 6l1-1"/>',
    more: '<circle cx="5" cy="12" r="1"/><circle cx="12" cy="12" r="1"/><circle cx="19" cy="12" r="1"/>',
  };
  const icon = (name, size = 18) => `<svg viewBox="0 0 24 24" width="${size}" height="${size}" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${paths[name]}</svg>`;
  const badge = (href) => href === "/rapport" ? ' <span class="shell-count" id="shell-report-count" hidden></span>' : "";
  const link = ([label, href, name, primary]) => `<a class="shell-link" href="${href}"${primary ? " data-primary" : ""}>${icon(name)}<span>${label}${badge(href)}</span></a>`;
  const skip = document.createElement("a");
  skip.className = "skip-link";
  skip.href = "#contenu";
  skip.textContent = "Aller au contenu";
  const nav = document.createElement("nav");
  nav.className = "shell";
  nav.setAttribute("aria-label", "Navigation principale");
  nav.innerHTML = `
    <div class="shell-inner">
      <a class="shell-brand" href="/" title="Accueil (efface la recherche affichée, garde le rapport et l'historique)">${icon("search", 24)} PANDITE</a>
      ${links.filter((entry) => entry[3]).map(link).join("")}
      <button class="shell-more" type="button" aria-expanded="false" aria-controls="shell-extra">${icon("more")} Plus</button>
      <div class="shell-extra" id="shell-extra">
        ${links.filter((entry) => !entry[3]).map(link).join("")}
        <div class="shell-footer">
          ${link(["Conditions", "/mentions-legales", "shield"])}
          <button class="shell-link" id="theme-btn" type="button" aria-pressed="false">${icon("theme")} Thème clair</button>
        </div>
      </div>
    </div>`;
  document.body.prepend(skip, nav);

  const more = nav.querySelector(".shell-more");
  const extra = nav.querySelector(".shell-extra");
  const setOpen = (open) => {
    nav.classList.toggle("open", open);
    more.setAttribute("aria-expanded", String(open));
  };
  // logo : accueil vierge, sans rouvrir la dernière recherche (rapport et historique gardés)
  nav.querySelector(".shell-brand").addEventListener("click", (event) => {
    try { sessionStorage.removeItem("pandite-active"); } catch {}
    if (location.pathname === "/" && typeof window.clearSearch === "function") {
      event.preventDefault();
      history.replaceState(null, "", "/");
      window.clearSearch();
    }
  });
  more.addEventListener("click", () => setOpen(!nav.classList.contains("open")));
  document.addEventListener("click", (event) => {
    if (!nav.contains(event.target) || event.target.closest("a")) {
      if (extra.contains(document.activeElement) && nav.classList.contains("open")) more.focus();
      setOpen(false);
    }
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && nav.classList.contains("open")) {
      event.preventDefault();
      more.focus();
      setOpen(false);
    }
  });

  function markCurrent() {
    const current = nav.querySelectorAll("a.shell-link");
    const active = [...current].find((item) => item.getAttribute("href") === location.pathname) || null;
    for (const item of current) {
      if (item === active) item.setAttribute("aria-current", "page");
      else item.removeAttribute("aria-current");
    }
    if (extra.contains(active)) more.setAttribute("aria-current", "page");
    else more.removeAttribute("aria-current");
  }
  markCurrent();

  let reportRequest = 0;
  async function showReportCount() {
    const request = ++reportRequest;
    const out = nav.querySelector("#shell-report-count");
    try {
      const response = await fetch("/api/dossiers");
      if (!response.ok || request !== reportRequest) return;
      const data = await response.json();
      if (request !== reportRequest) return;
      const active = data.items.find((item) => item.id === data.active_id);
      const n = active?.count || 0;
      out.textContent = `(${n})`;
      out.hidden = !active;
      out.setAttribute("aria-label", `${n} élément${n > 1 ? "s" : ""} dans le dossier actif`);
    } catch {}
  }
  showReportCount();
  window.addEventListener("focus", showReportCount);
  window.addEventListener("pandite:dossier", showReportCount);
})();

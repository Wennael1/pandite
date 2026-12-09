"use strict";
// Évènements et démarrage : chargé en dernier, une fois toutes les fonctions définies.

// ---------- évènements ----------
$("#report-btn").addEventListener("click", openReport);
updateReportBtn(); // dossier gardé dans le navigateur : bouton à jour dès le chargement
$("#report-close").addEventListener("click", () => $("#report-dialog").close());
$("#report-preview").addEventListener("click", previewReport);
$("#report-pdf").addEventListener("click", downloadReport);
$("#report-md").addEventListener("click", downloadMarkdown);
$("#report-bundle").addEventListener("click", downloadBundle);
$("#report-clear").addEventListener("click", () => {
  if (!report.items.size || confirm("Vider tout le dossier d'enquête (toutes les recherches) ?")) {
    report.items.clear(); updateReportBtn(); saveReport(); renderReportRows(); renderCards();
  }
});
$("#report-pick-confirmed").addEventListener("click", () => {
  for (const r of state.shown) if (bucket(r) === "confirmed") addToReport(r);
  updateReportBtn(); saveReport(); renderReportRows(); renderCards();
});
$("#review-save").addEventListener("click", saveReview);
$("#fr-end").addEventListener("change", showFramingExpiry);
$("#review-close").addEventListener("click", () => $("#review-dialog").close());
$("#search-form").addEventListener("submit", search);
$("#cancel-btn").addEventListener("click", cancelSearch);
$("#new-analysis").addEventListener("click", newAnalysis);
$("#attach").addEventListener("click", () => $("#img-file").click());
$("#img-file").addEventListener("change", (e) => pickImage(e.target.files[0]));
// glisser-déposer ou coller une image : bascule automatiquement sur le type « Image »
const toImage = () => { if (state.forcedType !== "image") selectType("image"); };
const box = $(".search-box");
["dragover", "dragenter"].forEach((t) => box.addEventListener(t, (e) => { e.preventDefault(); box.classList.add("over"); }));
["dragleave", "drop"].forEach((t) => box.addEventListener(t, (e) => { e.preventDefault(); box.classList.remove("over"); }));
box.addEventListener("drop", (e) => { const f = e.dataTransfer.files[0]; if (f) { toImage(); pickImage(f); } });
document.addEventListener("paste", (e) => {
  const f = [...(e.clipboardData?.files || [])].find((x) => x.type.startsWith("image/"));
  if (f) { e.preventDefault(); toImage(); pickImage(f); }
});
$("#q").addEventListener("input", refreshDetected);
function selectType(type) {
  document.querySelectorAll(".type").forEach((x) => {
    const on = x.dataset.type === type;
    x.classList.toggle("active", on);
    x.setAttribute("aria-checked", on ? "true" : "false");
  });
  state.forcedType = type;
  if ($("#input-type").value !== type) $("#input-type").value = type;
  const isImage = type === "image";
  $("#attach").hidden = !isImage;
  document.querySelector("label.advanced").hidden = isImage;
  $("#q").placeholder = isImage ? "Adresse d'une image (https://…), ou Fichier, glisser-déposer, Ctrl+V"
    : type === "company" ? "SIREN (9 chiffres), SIRET (14) ou nom d'entreprise"
    : "jane.doe@gmail.com, janedoe, +33 6 12 34 56 78, 8.8.8.8, Jane Doe, SIREN";
  if (!isImage) state.imgFile = null;
  refreshDetected();
  $("#q").focus();
}
// sélecteur de type (liste déroulante) : même effet que les anciens boutons .type
$("#input-type").addEventListener("change", (e) => selectType(e.target.value));
const knownType = (t) => [...$("#input-type").options].some((o) => o.value === t);
for (const b of document.querySelectorAll(".type")) {
  b.setAttribute("role", "radio");
  b.addEventListener("click", () => selectType(b.dataset.type));
}
$("#tabs").addEventListener("click", (e) => {
  const b = e.target.closest(".tab");
  if (!b) return;
  state.tab = b.dataset.filter;
  state.tabChosen = true;
  render();
});
// onglets au clavier (motif ARIA tablist) : flèches, Début, Fin ; les onglets masqués sont sautés
$("#tabs").addEventListener("keydown", (e) => {
  const tabs = [...$("#tabs").querySelectorAll(".tab")].filter((t) => !t.hidden);
  const i = tabs.indexOf(document.activeElement);
  if (i < 0) return;
  const next = { ArrowRight: i + 1, ArrowLeft: i - 1, Home: 0, End: tabs.length - 1 }[e.key];
  if (next === undefined) return;
  e.preventDefault();
  const t = tabs[(next + tabs.length) % tabs.length];
  t.click();
  t.focus();
});
$("#filter").addEventListener("input", (e) => { state.text = e.target.value; renderCards(); });
$("#export").addEventListener("click", exportJson);
$("#export-csv").addEventListener("click", () => exportServer("csv"));
$("#export-obsidian").addEventListener("click", () => exportServer("obsidian"));
$("#show-possible").addEventListener("change", (e) => { state.showPossible = e.target.checked; renderGraph(); });
$("#rerun").addEventListener("click", () => search());

// mode avancé : `wmn_all` (désactivé par défaut) remplace `wmn` ; null = modules actifs par défaut
let allModules = [];
function selectedModules() {
  const advanced = $("#mode").value === "advanced";
  const fingerprint = $("#web-fingerprint").checked;
  if ((!advanced && !fingerprint) || !allModules.length) return null;
  return allModules.filter((m) =>
    (m.enabled && !(advanced && m.name === "wmn")) ||
    (advanced && m.name === "wmn_all") || (fingerprint && m.name === "web_fingerprint")
  ).map((m) => m.name);
}

const INPUT_LABEL = { email: "Email", username: "Pseudo", phone: "Téléphone", ip: "IP", domain: "Domaine", name: "Nom", company: "Entreprise / SIREN", image: "Image" };
// santé des sources sur 7 jours (/api/health/sites), agrégée par module
async function moduleHealth() {
  try {
    const { sites } = await (await fetch("/api/health/sites")).json();
    const by = {};
    for (const s of sites) {
      const h = (by[s.module] ||= { total: 0, success: 0, unknown: 0, error: 0, lat: 0 });
      h.total += s.total; h.success += s.success; h.unknown += s.unknown; h.error += s.error;
      h.lat += (s.avg_latency_ms || 0) * s.total;
    }
    return by;
  } catch { return {}; }
}

async function showModules() {
  const health = await moduleHealth();
  const order = ["email", "username", "phone", "domain", "ip", "name", "company", "image"];
  const groups = order.map((t) => {
    const mods = allModules.filter((m) => m.inputs.includes(t));
    if (!mods.length) return document.createTextNode("");
    const sec = el("section", "mod-group");
    sec.append(el("h3", null, `${INPUT_LABEL[t]} (${mods.filter((m) => m.enabled).length} actifs)`));
    const ul = el("ul");
    mods.forEach((m) => {
      const li = el("li", m.enabled ? "" : "off");
      li.append(el("b", null, m.name), el("span", null, ` — ${m.description || ""}`));
      if (!m.enabled) li.append(el("span", "tag", " désactivé par défaut"));
      const h = health[m.name];
      if (h && h.total) {
        const rate = Math.round((100 * h.success) / h.total);
        const tag = el("span", `tag health ${rate >= 80 ? "ok" : rate >= 50 ? "warn" : "bad"}`,
          ` ${rate} % de réponses nettes · ${Math.round(h.lat / h.total)} ms`);
        tag.title = `7 derniers jours : ${h.success} nettes, ${h.unknown} inconnues, ${h.error} erreurs sur ${h.total}`;
        li.append(tag);
      }
      ul.append(li);
    });
    sec.append(ul);
    return sec;
  });
  $("#modules-list").replaceChildren(...groups);
  $("#modules-dialog").showModal();
}
$("#module-count").addEventListener("click", showModules);
$("#modules-close").addEventListener("click", () => $("#modules-dialog").close());

// nombre de modules actifs par type, affiché dans les choix de type
function showTypeCounts(mods) {
  for (const b of document.querySelectorAll(".type[data-type]")) {
    const type = b.dataset.type;
    if (!type) continue; // « Auto »
    const types = type === "domain" ? ["domain", "ip"] : [type];
    const n = mods.filter((m) => m.enabled && m.inputs.some((i) => types.includes(i))).length;
    let c = b.querySelector(".n");
    if (!c) { c = el("span", "n"); b.append(c); }
    c.textContent = n;
    b.title = `${n} module${n > 1 ? "s" : ""} actif${n > 1 ? "s" : ""}`;
  }
}

const modulesLoaded = fetch("/api/modules").then((r) => r.json()).then((mods) => {
  allModules = mods;
  $("#web-fingerprint").disabled = !mods.some((m) => m.name === "web_fingerprint");
  updateModuleCount();
  showTypeCounts(mods);
}).catch(() => {});

// thème clair / sombre : voir theme.js (commun à toutes les pages)

// ---------- raccourcis clavier ----------
document.addEventListener("keydown", (e) => {
  const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement?.tagName);
  if ((e.key === "/" && !typing) || (e.key === "k" && (e.ctrlKey || e.metaKey))) {
    e.preventDefault(); $("#q").focus(); $("#q").select();
  } else if (e.key === "Escape" && document.activeElement === $("#q")) {
    $("#q").blur();
  }
});

refreshDetected();

// conditions d'utilisation : accord obligatoire avant la première recherche (vérifié aussi par le serveur)
let markTermsAccepted;
const termsAccepted = new Promise((resolve) => { markTermsAccepted = resolve; });
function showTerms() {
  const d = $("#terms-dialog");
  if (!d.open) d.showModal();
}
$("#terms-dialog").addEventListener("cancel", (e) => e.preventDefault()); // Échap ne contourne pas l'accord
$("#terms-check").addEventListener("change", (e) => { $("#terms-accept").disabled = !e.target.checked; });
$("#terms-accept").addEventListener("click", async () => {
  $("#terms-accept").disabled = true;
  try {
    const r = await fetch("/api/terms", { method: "POST" });
    if (!r.ok) throw new Error();
    $("#terms-error").hidden = true;
    markTermsAccepted();
    $("#terms-dialog").close();
    $("#error").hidden = true;
    $("#q").focus();
  } catch {
    $("#terms-accept").disabled = false;
    $("#terms-error").textContent = "L'accord n'a pas pu être enregistré (serveur injoignable ?). Réessayez.";
    $("#terms-error").hidden = false;
  }
});
fetch("/api/terms").then((r) => r.json()).then((t) => {
  if (t.history_days) $("#terms-days").textContent = t.history_days;
  if (t.accepted) markTermsAccepted();
  else showTerms();
}).catch(() => {});

// historique des recherches
// menu commun (shell.js) : /#historique, /#rapport et /#modules ouvrent les fenêtres correspondantes
function openHistory() { renderHistory(); loadCompareChoices(); $("#history-dialog").showModal(); }
$("#compare-go").addEventListener("click", runCompare);
const ROUTES = { "#historique": openHistory, "#rapport": openReport, "#modules": () => modulesLoaded.finally(showModules) };
function route() {
  const open = ROUTES[location.hash];
  if (!open) return;
  document.querySelectorAll("dialog[open]").forEach((d) => d.close());
  open();
}
window.addEventListener("hashchange", route);
// fermer la fenêtre efface l'ancre : un nouveau clic sur le menu la rouvre
for (const id of ["#history-dialog", "#report-dialog", "#modules-dialog"])
  $(id).addEventListener("close", () => { if (ROUTES[location.hash]) history.replaceState(null, "", location.pathname + location.search); });
route();
$("#history-close").addEventListener("click", () => $("#history-dialog").close());

// lien direct : /?q=...&type=email
const params = new URLSearchParams(location.search);
termsAccepted.then(async () => {
  await Promise.all([loadReviews(), loadDossier(), loadCaptures()]); // relectures, notes et captures (serveur)
  // Restaurer la dernière recherche seulement après l'accord, car elle peut afficher des images externes.
  loadHistory(!params.get("q"));
  if (!state.history.length || params.get("q")) $("#q").focus();
  if (params.get("q")) {
    $("#q").value = params.get("q");
    const t = params.get("type");
    if (t && knownType(t)) selectType(t);
    refreshDetected();
    $("#search-form").requestSubmit();
  }
});

// ---------- bandeau « connecter Google » (1re visite, tant que non connecté et non refusé) ----------
(async () => {
  let seen = null;
  try { seen = localStorage.getItem("google-banner"); } catch {}
  if (seen) return;
  await termsAccepted; // une chose à la fois : d'abord l'accord, ensuite la proposition Google
  try {
    const acc = await (await fetch("/api/account")).json();
    if (acc.google) { const a = document.querySelector('.shell a[href="/comptes"] span'); if (a) a.textContent = "Mes comptes · Google"; }
    else if (acc.ghunt_available) $("#google-banner").hidden = false;
  } catch {}
})();
$("#banner-later").addEventListener("click", () => {
  $("#google-banner").hidden = true;
  try { localStorage.setItem("google-banner", "later"); } catch {}
});

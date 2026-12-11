"use strict";
// Évènements et démarrage : chargé en dernier, une fois toutes les fonctions définies.

// ---------- évènements ----------
// le dossier se consulte et s'édite sur l'écran Rapport (/rapport) ; ici, seulement le compteur
$("#report-btn").addEventListener("click", () => { location.href = "/rapport"; });
updateReportBtn(); // dossier gardé dans le navigateur : bouton à jour dès le chargement
$("#review-save").addEventListener("click", saveReview);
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

let aiInvestigationQuery = null;
function renderInvestigationAI() {
  $("#investigation-ai").hidden = !state.done || state.cancelled || state.interrupted || !state.shown.length;
  if (state.query !== aiInvestigationQuery) {
    $("#ai-investigation-result").hidden = true;
    $("#ai-investigation-status").textContent = "";
    aiInvestigationQuery = state.query;
  }
}

$("#ai-investigate").addEventListener("click", async () => {
  if (!state.done || $("#investigation-ai").hidden) return;
  const query = state.query;
  const priority = ["confirmed", "probable", "possible", "info", "rejected", "links", "notfound", "unknown", "action"];
  const entries = state.shown.map((result) => {
    const category = bucket(result);
    return { result, level: STATUS_TEXT[category], rank: priority.indexOf(category), query };
  }).sort((a, b) => a.rank - b.rank);
  const status = $("#ai-investigation-status");
  const proposal = await panditeAI.run($("#ai-investigate"), status, "enquete", entries);
  if (!proposal || state.query !== query) return;
  $("#ai-investigation-summary").textContent = proposal.synthese;
  $("#ai-investigation-pivots").replaceChildren(...proposal.pivots.map((pivot) => {
    const item = el("div", "pivot-chip guess");
    const button = el("button", "btn small", `Préremplir · ${pivot.valeur}`);
    button.type = "button";
    button.addEventListener("click", () => {
      $("#q").value = pivot.valeur;
      selectType(pivot.type);
    });
    item.append(button, el("span", null, pivot.raison));
    return item;
  }));
  const dorks = $("#ai-investigation-dorks");
  dorks.querySelector("ul").replaceChildren(...proposal.dorks.map((dork) => el("li", null, dork)));
  dorks.hidden = !proposal.dorks.length;
  $("#ai-investigation-result").hidden = false;
  status.textContent = "Suggestion générée par IA, à vérifier.";
});

const typeSelect = $("#input-type");
const knownType = (type) => [...typeSelect.options].some((option) => option.value === type);
const detected = $("#detected");
function updateTypeLabel() {
  const hint = detected.textContent;
  $("#type-label").textContent = typeSelect.value ? typeSelect.selectedOptions[0].textContent :
    (Object.values(TYPE_LABEL).includes(hint) ? `Auto · ${hint}` : "Auto");
}
new MutationObserver(updateTypeLabel).observe(detected, { childList: true });

function selectType(type, focusQuery = true) {
  state.forcedType = type;
  typeSelect.value = type;
  const isImage = type === "image";
  $("#attach").hidden = !isImage;
  $("#mode").hidden = isImage;
  $(".search-opts").hidden = isImage;
  $("#q").placeholder = isImage ? "Adresse d’une image (https://…)"
    : type === "company" ? "SIREN, SIRET ou nom d’entreprise"
    : type === "aircraft" ? "Immatriculation ou adresse ICAO 24 bits"
    : "Email, pseudo, téléphone, domaine, SIREN…";
  if (!isImage) {
    state.imgFile = null;
    $("#img-file").value = "";
  }
  refreshDetected();
  updateTypeLabel();
  if (focusQuery) $("#q").focus();
}
typeSelect.addEventListener("change", () => selectType(typeSelect.value, false));
$("#mode").addEventListener("keydown", (e) => {
  if (e.key === "Escape") $("#mode").classList.add("tooltip-dismissed");
});
$("#mode").addEventListener("focusin", () => $("#mode").classList.remove("tooltip-dismissed"));
$("#mode").addEventListener("pointerenter", () => $("#mode").classList.remove("tooltip-dismissed"));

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
  const advanced = $("#mode input:checked").value === "advanced";
  const fingerprint = $("#web-fingerprint").checked;
  if ((!advanced && !fingerprint) || !allModules.length) return null;
  return allModules.filter((m) =>
    (m.enabled && !(advanced && m.name === "wmn")) ||
    (advanced && m.name === "wmn_all") || (fingerprint && m.name === "web_fingerprint")
  ).map((m) => m.name);
}

fetch("/api/modules").then((r) => r.json()).then((mods) => {
  allModules = mods;
  $("#web-fingerprint").disabled = !mods.some((m) => m.name === "web_fingerprint");
  updateModuleCount();
}).catch(() => {});

// thème clair / sombre : voir theme.js (commun à toutes les pages)

// ---------- raccourcis clavier ----------
enableCardNavigation($("#cards"), ".card");
document.addEventListener("keydown", (e) => {
  const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement?.tagName);
  if ((e.key === "/" && !typing) || (e.key === "k" && (e.ctrlKey || e.metaKey))) {
    e.preventDefault(); $("#q").focus(); $("#q").select();
  } else if (e.key === "Escape" && document.activeElement === $("#q")) {
    $("#q").blur();
  }
});

refreshDetected();

// conditions d'utilisation : voir terms.js (commun aux écrans Enquête, Historique, Rapport)
termsAccepted.then(() => { $("#error").hidden = true; });

// lien direct : /?q=...&type=email
const params = new URLSearchParams(location.search);
termsAccepted.then(async () => {
  try { await initializeDossier(); } catch (e) { fail(`Dossier indisponible. ${e.message}`); }
  // Restaurer la dernière recherche après l'accord et le chargement des relectures.
  const q = params.get("q");
  const type = params.get("type");
  const relaunchId = new URLSearchParams(location.hash.slice(1)).get("relance");
  const reopenId = new URLSearchParams(location.hash.slice(1)).get("ouvrir");
  const reopenCard = new URLSearchParams(location.hash.slice(1)).get("fiche");
  if (reopenId) {
    $("#search-wait").textContent = "Chargement des résultats…";
    const snapshot = await fetchSnapshot(reopenId).catch(() => null);
    $("#search-wait").textContent = "";
    if (snapshot) {
      restoreSnapshot(snapshot);
      if (reopenCard) {
        const shown = state.shown.find((result) => cardId(result) === reopenCard);
        const result = shown || state.results.find((item) => cardId(item) === reopenCard);
        if (shown) focusCard(shown);
        if (result) openCardDetails(result);
      }
      window.history.replaceState(null, "", "/");
    } else fail("Les résultats de cette recherche ne sont plus disponibles sur le serveur.");
    return;
  }
  if (!q && !type && !relaunchId) {
    const snapshot = await activeSnapshot();
    if (snapshot) restoreSnapshot(snapshot);
  }
  if (relaunchId && /^\d+$/.test(relaunchId)) {
    try {
      const response = await fetch(`/api/history/${relaunchId}/relaunch`);
      if (!response.ok) throw new Error();
      const previous = await response.json();
      const mode = previous.mode === "advanced" ? "advanced" : "simple";
      const fingerprint = previous.modules?.includes("web_fingerprint") || false;
      $("#q").value = previous.query;
      $("#mode input[value=" + mode + "]").checked = true;
      $("#web-fingerprint").checked = fingerprint;
      state.relaunch = { ...previous, mode, fingerprint };
      selectType(knownType(previous.type) ? previous.type : "");
      $("#search-wait").textContent = "Recherche préremplie. Cliquez sur Analyser pour la relancer.";
      window.history.replaceState(null, "", "/");
    } catch {
      fail("Cette recherche n’est plus disponible dans cet historique.");
    }
    return;
  }
  if (type && knownType(type)) selectType(type, false);
  if (!state.activeId || q) $("#q").focus();
  if (q) {
    $("#q").value = q;
    refreshDetected();
    $("#search-form").requestSubmit();
  }
});

window.addEventListener("focus", async () => {
  if (!report.id && !dossier.migrated) return;
  await dossierWrite;
  try {
    const { active_id: active } = await dossierRequest("/api/dossiers");
    if (active === report.id) return;
    applyDossier(active ? await dossierRequest(dossierPath(active)) : undefined);
    await loadCaptures();
    render();
  } catch (e) {
    fail(`Dossier actif indisponible. ${e.message}`);
  }
});

// Le serveur indique l'état Google avec la page, avant le premier affichage.
termsAccepted.then(() => {
  const { google } = document.body.dataset;
  if (google === "available") $("#google-banner").hidden = false;
  if (google === "connected") {
    const link = document.querySelector('.shell a[href="/comptes"] span');
    if (link) link.textContent = "Mes comptes · Google";
  }
});
$("#banner-later").addEventListener("click", () => {
  $("#google-banner").hidden = true;
  try { localStorage.setItem("google-banner", "later"); } catch {}
});

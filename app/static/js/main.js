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
  await Promise.all([loadReviews(), loadDossier(), loadCaptures()]); // relectures, notes et captures (serveur)
  // Restaurer la dernière recherche après l'accord et le chargement des relectures.
  const q = params.get("q");
  const type = params.get("type");
  loadHistory(!q && !type);
  if (type && knownType(type)) selectType(type, false);
  if (!state.activeId || q) $("#q").focus();
  if (q) {
    $("#q").value = q;
    refreshDetected();
    $("#search-form").requestSubmit();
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

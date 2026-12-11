"use strict";
// Écran Rapport (/rapport) : dossier réordonnable à gauche, aperçu en direct à droite, exports en haut.
// Les données du dossier proviennent du serveur.

// ---------- liste des éléments du dossier ----------
const reportRowsBox = $("#report-rows");
let dragKey = null;

function announce(text) { $("#report-live").textContent = text; }

function dossierChanged() {
  updateReportBtn();
  renderReportRows();
  refreshSummaryDraft();
  showPickConfirmed();
  rebuildDossierAnalysis();
  schedulePreview();
}

function updateReportExports() {
  const hasRows = Boolean(report.items.size);
  for (const id of ["#report-bundle", "#report-json", "#report-json-redacted", "#report-csv", "#report-obsidian"]) {
    $(id).disabled = !hasRows;
  }
  const includeTimeline = $("#report-include-timeline").checked;
  const hasTimeline = includeTimeline && visibleDossierTimeline().length;
  for (const id of ["#report-md", "#report-pdf"]) {
    $(id).disabled = (includeTimeline && dossierAnalysisLoading) || (!hasRows && !hasTimeline);
  }
}

function renderReportRows(focus = null) {
  const entries = reportEntries();
  $("#report-rows-count").textContent = entries.length;
  updateReportExports();
  $("#report-clear").disabled = !entries.length;
  $("#ai-report").disabled = !entries.length;
  if (!entries.length) {
    const li = el("li", "report-empty");
    li.append(el("p", null, "Le dossier est vide."));
    const p = el("p", "muted");
    const a = el("a", null, "écran Enquête");
    a.href = "/";
    p.append("Lancez une recherche sur l'", a, ", puis ajoutez les résultats qui concernent la personne avec « + Rapport » : ils s'accumulent ici.");
    li.append(p);
    reportRowsBox.replaceChildren(li);
    return;
  }
  reportRowsBox.replaceChildren(...entries.map((it, i) => reportRowNode(it, i, entries.length)));
  if (focus) reportRowsBox.querySelector(`[data-key="${CSS.escape(focus.key)}"] ${focus.sel}`)?.focus();
}

function iconButton(cls, label, svgPath) {
  const b = el("button", `btn small icon ${cls}`);
  b.type = "button";
  b.setAttribute("aria-label", label);
  b.title = label;
  b.innerHTML = `<svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="${svgPath}"/></svg>`;
  return b;
}

function reportRowNode(it, index, total) {
  const r = it.result;
  const key = reportKey(r);
  const li = el("li", "report-row");
  li.dataset.key = key;
  li.id = `dossier-element-${index + 1}`;
  li.tabIndex = index === 0 ? 0 : -1;
  li._result = r;
  const head = el("div", "report-row-head");
  const grip = el("span", "report-row-grip");
  grip.setAttribute("aria-hidden", "true");
  grip.textContent = "⠿";
  grip.draggable = !report.archived; // seule la poignée se glisse : le texte des champs reste sélectionnable
  const title = el("div", "report-row-title");
  title.append(el("strong", null, r.platform));
  if (it.query?.value) title.append(el("span", "report-row-query", `${TYPE_LABEL[it.query.type] || "Recherche"} · ${it.query.value}`));
  if (r.url && safeUrl(r.url)) {
    const a = el("a", "report-row-url", r.url);
    a.href = safeUrl(r.url); a.target = "_blank"; a.rel = "noopener noreferrer";
    title.append(a);
  }
  const moves = el("div", "report-row-moves");
  const up = iconButton("up", `Monter ${r.platform}`, "M12 19V5m-6 6 6-6 6 6");
  const down = iconButton("down", `Descendre ${r.platform}`, "M12 5v14m-6-6 6 6 6-6");
  const rm = iconButton("rm", `Retirer ${r.platform} du dossier`, "M18 6 6 18M6 6l12 12");
  up.disabled = index === 0;
  down.disabled = index === total - 1;
  up.addEventListener("click", () => move(key, -1, ".up"));
  down.addEventListener("click", () => move(key, 1, ".down"));
  rm.addEventListener("click", () => {
    const next = reportEntries()[index + 1] || reportEntries()[index - 1];
    report.items.delete(key);
    saveReport();
    dossierChanged();
    announce(`${r.platform} retiré du dossier.`);
    const target = next && reportRowsBox.querySelector(`[data-key="${CSS.escape(reportKey(next.result))}"] .rm`);
    (target || $("#report-clear")).focus();
  });
  moves.append(up, down, rm);
  head.append(grip, title, moves);

  const ctrls = el("div", "report-row-ctrls");
  const levelId = `lv-${index}`, evId = `ev-${index}`;
  const levelLabel = el("label", "sr-only", `Fiabilité de ${r.platform}`);
  levelLabel.htmlFor = levelId;
  const sel = el("select", "field report-row-level");
  sel.id = levelId;
  const level = entryLevel(it);
  LEVELS.forEach((lv) => { const o = el("option", null, lv); o.value = lv; o.selected = lv === level; sel.append(o); });
  sel.classList.add(LEVEL_CLASS(level));
  sel.addEventListener("change", () => {
    it.level = sel.value;
    sel.className = `field report-row-level ${LEVEL_CLASS(sel.value)}`;
    saveReport();
    refreshSummaryDraft();
    rebuildDossierAnalysis();
  });
  const evLabel = el("label", "sr-only", `Preuve du lien pour ${r.platform}`);
  evLabel.htmlFor = evId;
  const ev = el("input", "field report-row-ev");
  ev.id = evId;
  ev.type = "text";
  ev.placeholder = "Preuve du lien (ex. même avatar, lien dans la bio)";
  ev.value = entryEvidence(it);
  ev.addEventListener("input", () => { it.evidence = ev.value; saveReport(); schedulePreview(); });
  ctrls.append(levelLabel, sel, evLabel, ev);
  const rv = reviewOf(r);
  if (rv?.verdict) ctrls.append(el("span", `badge ${rv.verdict === "validated" ? "ok" : "warn"}`,
    rv.verdict === "validated" ? "Validé" : "Faux positif"));
  if (fromRejected(r)) ctrls.append(el("span", "badge warn", `À revoir · ${REJECTED_ORIGIN}`));
  li.append(head, ctrls);

  // glisser-déposer (bonus : les boutons ↑ ↓ font la même chose au clavier)
  grip.addEventListener("dragstart", (e) => {
    dragKey = key;
    li.classList.add("dragging");
    e.dataTransfer.effectAllowed = "move";
    e.dataTransfer.setData("text/plain", r.platform);
    e.dataTransfer.setDragImage(li, 16, 16);
  });
  grip.addEventListener("dragend", () => { dragKey = null; li.classList.remove("dragging"); });
  li.addEventListener("dragover", (e) => {
    if (!dragKey || dragKey === key) return;
    e.preventDefault();
    const after = e.clientY > li.getBoundingClientRect().top + li.offsetHeight / 2;
    li.classList.toggle("drop-before", !after);
    li.classList.toggle("drop-after", after);
  });
  li.addEventListener("dragleave", () => li.classList.remove("drop-before", "drop-after"));
  li.addEventListener("drop", (e) => {
    if (!dragKey) return;
    e.preventDefault();
    const after = li.classList.contains("drop-after");
    li.classList.remove("drop-before", "drop-after");
    const keys = [...report.items.keys()].filter((k) => k !== dragKey);
    const before = after ? keys[keys.indexOf(key) + 1] ?? null : key;
    if (placeReportItem(dragKey, before)) {
      const moved = report.items.get(dragKey);
      renderReportRows();
      rebuildDossierAnalysis();
      announce(`${moved.result.platform} déplacé en position ${[...report.items.keys()].indexOf(dragKey) + 1}.`);
    }
  });
  return li;
}

function move(key, delta, sel) {
  if (!moveReportItem(key, delta)) return;
  const pos = [...report.items.keys()].indexOf(key) + 1;
  const total = report.items.size;
  // le bouton peut devenir inactif en bout de liste : le focus passe alors à son voisin
  const focusSel = (delta < 0 && pos === 1) ? ".down" : (delta > 0 && pos === total) ? ".up" : sel;
  renderReportRows({ key, sel: focusSel });
  rebuildDossierAnalysis();
  announce(`${report.items.get(key).result.platform} : position ${pos} sur ${total}.`);
}

// ---------- aperçu en direct ----------
let previewTimer = null, previewSeq = 0;
function schedulePreview() {
  clearTimeout(previewTimer);
  $("#preview-state").textContent = "Mise à jour…";
  previewTimer = setTimeout(updatePreview, 250);
}
async function updatePreview() {
  const seq = ++previewSeq;
  const model = reportModel({ persist: false });
  const frame = $("#report-frame");
  if (!model.rows.length && !model.timeline?.length) {
    frame.srcdoc = `<!doctype html><html lang="fr"><head><meta charset="utf-8"><title>Aperçu du rapport</title>
      <style>body{font:14px system-ui;color:#52525b;background:white;padding:24px}h1{font-size:16px}</style></head>
      <body><main><h1>Aperçu du rapport</h1><p>Ajoutez un élément au dossier pour afficher son aperçu.</p></main></body></html>`;
    $("#preview-state").textContent = "";
    return;
  }
  // logos lus sur ce serveur (/api/icon, en cache) ; pas de photo de profil : aucune requête vers un site tiers
  const domains = [...new Set(model.rows.map((x) => domainOf(x.result)).filter(Boolean))];
  const icons = new Map(await Promise.all(domains.map(async (d) => [d, await iconData(d)])));
  if (seq !== previewSeq) return;
  const html = reportHtml(reportContent(model, { icons }), icons)
    .replace("<head>", '<head><base target="_blank"><meta name="referrer" content="no-referrer">'
      // page A4 réduite pour tenir dans la colonne d'aperçu
      + "<style>@media (max-width: 860px) { html { zoom: .7; } body { margin: 0 auto; } }</style>");
  frame.srcdoc = html; // cadre isolé (sandbox) : aucun script, aucun accès à cette page
  $("#preview-state").textContent = `${model.rows.length} élément${model.rows.length > 1 ? "s" : ""}`;
}

// ---------- en-tête, textes, cadrage : enregistrés au fil de la saisie ----------
let persistTimer = null;
function persistSoon() {
  clearTimeout(persistTimer);
  persistTimer = setTimeout(() => { persistTimer = null; reportModel({ persist: true }); }, 800);
}
for (const id of [...Object.values(REPORT_META_FIELDS), "#rm-summary", "#rm-notes", ...Object.values(FRAMING_FIELDS)]) {
  $(id).addEventListener("input", (event) => {
    if (event.target.dataset.ai && !event.target.value.trim()) {
      delete event.target.dataset.ai;
      markReportAI();
    }
    persistSoon();
    schedulePreview();
  });
}
$("#fr-end").addEventListener("change", showFramingExpiry);
$("#report-redacted").addEventListener("change", schedulePreview);
$("#report-include-timeline").addEventListener("change", () => { updateReportExports(); schedulePreview(); });
enableCardNavigation(reportRowsBox, ".report-row");
// saisie pas encore enregistrée : enregistrée en quittant la page (les valeurs par défaut, jamais)
window.addEventListener("pagehide", () => {
  if (!persistTimer) return;
  clearTimeout(persistTimer);
  persistTimer = null;
  reportModel({ persist: true });
});
$("#summary-reset").addEventListener("click", () => {
  $("#rm-summary").value = draftSummary(reportEntries(), reportTargets());
  $("#rm-summary").dataset.auto = $("#rm-summary").value;
  delete $("#rm-summary").dataset.ai;
  markReportAI();
  persistSoon();
  schedulePreview();
});

$("#ai-report").addEventListener("click", async () => {
  const entries = reportEntries().map((entry) => ({
    ...entry, level: entryLevel(entry), evidence: entryEvidence(entry),
  }));
  if (!entries.length) return;
  const status = $("#ai-report-status");
  const suggestion = await panditeAI.run($("#ai-report"), status, "rapport", entries, {
    analyst: $("#rm-analyst").value.trim(), client: $("#rm-client").value.trim(),
  });
  if (!suggestion) return;
  const summary = $("#rm-summary"), analysis = $("#rm-analysis");
  if ((summary.value.trim() || analysis.value.trim()) &&
      !confirm("Remplacer la synthèse et l’analyse actuelles par le brouillon généré par IA ?")) return;
  summary.value = suggestion.synthese;
  analysis.value = suggestion.analyse;
  summary.dataset.ai = analysis.dataset.ai = "true";
  markReportAI();
  persistSoon();
  schedulePreview();
});

// ---------- actions sur le dossier ----------
$("#report-clear").addEventListener("click", () => {
  if (!report.items.size || !confirm("Vider tout le dossier d'enquête (toutes les recherches) ?")) return;
  report.items.clear();
  saveReport();
  dossierChanged();
  announce("Dossier vidé.");
});
// résultats confirmés et probables de la recherche ouverte sur l'écran Enquête
$("#report-pick-confirmed").addEventListener("click", () => {
  const before = report.items.size;
  for (const r of state.shown) if (["confirmed", "probable"].includes(bucket(r)) && !report.items.has(reportKey(r))) addToReport(r);
  saveReport();
  dossierChanged();
  announce(`${report.items.size - before} élément(s) ajouté(s).`);
});
function showPickConfirmed() {
  const btn = $("#report-pick-confirmed");
  const n = state.shown.filter((r) => ["confirmed", "probable"].includes(bucket(r)) && !report.items.has(reportKey(r))).length;
  btn.hidden = !n;
  if (n) btn.textContent = `Ajouter les ${n} confirmés et probables de « ${state.query.value} »`;
}

// ---------- exports ----------
const dossierResults = () => reportEntries().map((it) => it.result);
const dossierQuery = () => { const t = reportTargets(); return t.length === 1 ? { ...t[0], raw: t[0].value } : null; };
$("#report-pdf").addEventListener("click", downloadReport);
$("#report-md").addEventListener("click", downloadMarkdown);
$("#report-bundle").addEventListener("click", downloadBundle);
$("#report-json").addEventListener("click", () => exportDossierJson(false));
$("#report-json-redacted").addEventListener("click", () => exportDossierJson(true));
for (const kind of ["csv", "obsidian"]) {
  $(`#report-${kind}`).addEventListener("click", () => exportServer(kind, {
    query: dossierQuery(), results: dossierResults(), redacted: $("#report-redacted").checked, btn: $(`#report-${kind}`),
  }));
}

// ---------- gestion des dossiers ----------
let dossierList = { active_id: null, items: [] };
let dossierBusy = false;
let dossierLoaded = false;
const dossierSelect = $("#dossier-select");
const dossierName = $("#dossier-name");

function managerControls() {
  dossierSelect.disabled = dossierBusy || !dossierList.items.length;
  for (const id of ["#dossier-archive", "#dossier-delete", "#dossier-rename"]) {
    $(id).disabled = dossierBusy || !report.id;
  }
  for (const id of ["#dossier-create", "#dossier-import"]) $(id).disabled = dossierBusy || !dossierLoaded;
  $("#dossier-archive").textContent = report.archived ? "Restaurer" : "Archiver";
  $("#dossier-import-target").options[1].disabled = !report.id || report.archived;
  if ($("#dossier-import-target").options[1].disabled) $("#dossier-import-target").value = "";
  $("#dossier-content").inert = dossierBusy || !report.id;
  $("#dossier-analysis-content").inert = dossierBusy || !report.id;
  $("#dossier-exports").inert = dossierBusy || !report.id;
  for (const id of [...Object.values(REPORT_META_FIELDS), "#rm-summary", "#rm-notes", ...Object.values(FRAMING_FIELDS)]) {
    $(id).readOnly = report.archived;
  }
  for (const node of reportRowsBox.querySelectorAll("button,input,select")) {
    if (report.archived) node.disabled = true;
  }
  for (const id of ["#report-clear", "#report-pick-confirmed", "#summary-reset", "#ai-report"]) {
    if (report.archived) $(id).disabled = true;
  }
  if (!report.archived) $("#summary-reset").disabled = false;
}
async function refreshManager({ id, activate = false } = {}) {
  dossierList = await dossierRequest("/api/dossiers");
  const picked = id || dossierList.active_id;
  dossierSelect.replaceChildren(el("option", null, "Aucun dossier sélectionné"));
  dossierSelect.options[0].value = "";
  dossierSelect.options[0].disabled = true;
  for (const item of dossierList.items) {
    const label = `${item.name}${item.archived ? " (archivé)" : item.id === dossierList.active_id ? " (actif)" : ""}`;
    const option = el("option", null, label);
    option.value = item.id;
    dossierSelect.append(option);
  }
  const pickedEntry = dossierList.items.find((item) => item.id === picked);
  if (pickedEntry && activate && !pickedEntry.archived && picked !== dossierList.active_id) {
    await dossierRequest(dossierPath(picked) + "/active", "PUT");
    return refreshManager({ id: picked });
  }
  applyDossier(pickedEntry ? await dossierRequest(dossierPath(picked)) : undefined);
  await loadCaptures();
  dossierName.value = pickedEntry?.name || "";
  dossierSelect.value = report.id || "";
  loadReportMeta();
  renderReportRows();
  refreshSummaryDraft();
  showPickConfirmed();
  void loadDossierAnalysis();
  dossierLoaded = true;
}
async function managerAction(message, action, success) {
  if (dossierBusy) return;
  dossierBusy = true;
  managerControls();
  const status = $("#dossier-status");
  status.textContent = message;
  $("#dossier-reload").hidden = true;
  try {
    if (persistTimer) {
      clearTimeout(persistTimer);
      persistTimer = null;
      reportModel({ persist: true });
    }
    await dossierWrite;
    await action();
    status.textContent = success || (report.id
      ? (report.archived ? "Dossier archivé." : "Dossier actif.")
      : "Aucun dossier actif. Créez un dossier ou restaurez un dossier archivé.");
  } catch (e) {
    status.textContent = `Opération impossible. ${e.message}`;
    dossierSelect.value = report.id || "";
    $("#dossier-reload").hidden = false;
  } finally {
    dossierBusy = false;
    managerControls();
  }
}
function loadManager() {
  return managerAction("Chargement des dossiers…", async () => {
    await initializeDossier();
    const snap = await activeSnapshot();
    if (snap) {
      Object.assign(state, { query: snap.query, historyId: snap.historyId, results: snap.results });
      state.shown = dedupResults(state.results);
    }
    await refreshManager();
  });
}

dossierSelect.addEventListener("change", () => {
  const id = dossierSelect.value;
  managerAction("Chargement du dossier…", () => refreshManager({ id, activate: true }));
});
$("#dossier-reload").addEventListener("click", loadManager);
$("#dossier-name-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const rename = event.submitter?.id === "dossier-rename";
  const name = dossierName.value.trim();
  if (!name) {
    dossierMessage("Saisissez un nom de dossier.");
    dossierName.focus();
    return;
  }
  managerAction(rename ? "Renommage…" : "Création…", async () => {
    const result = await dossierRequest(rename ? dossierPath() : "/api/dossiers", rename ? "PATCH" : "POST", { name });
    await refreshManager({ id: result.id });
  }, rename ? "Dossier renommé." : "Dossier créé.");
});
$("#dossier-archive").addEventListener("click", () => {
  const archived = !report.archived;
  managerAction(archived ? "Archivage…" : "Restauration…", async () => {
    const result = await dossierRequest(dossierPath(), "PATCH", { archived });
    await refreshManager({ id: result.id, activate: !archived });
  }, archived ? "Dossier archivé." : "Dossier restauré.");
});
$("#dossier-delete").addEventListener("click", () => {
  const name = dossierList.items.find((item) => item.id === report.id)?.name;
  if (!confirm(`Supprimer « ${name} » et tous ses éléments, notes, journaux et preuves ?`)) return;
  managerAction("Suppression…", async () => {
    await dossierRequest(dossierPath(), "DELETE");
    await refreshManager();
    dossierName.focus();
  }, "Dossier supprimé.");
});
$("#dossier-import-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const file = $("#dossier-file").files[0];
  const current = $("#dossier-import-target").value === "current";
  if (!file) return;
  if (file.size > 16 * 1024 * 1024) {
    dossierMessage("Fichier trop volumineux (16 Mio maximum).");
    return;
  }
  managerAction("Vérification et import…", async () => {
    const result = await dossierRequest(current ? dossierPath() + "/import" : "/api/dossiers/import", "POST", file);
    $("#dossier-file").value = "";
    await refreshManager({ id: result.id });
  }, "Import terminé.");
});

renderReportRows();
loadReportMeta();
managerControls();
schedulePreview();
termsInfo.then((terms) => {
  if ("accepted" in terms) return;
  dossierMessage("Le serveur est injoignable. Réessayez de charger les dossiers.");
  $("#dossier-reload").hidden = false;
});
termsAccepted.then(loadManager);

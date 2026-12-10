"use strict";
// Écran Rapport (/rapport) : dossier réordonnable à gauche, aperçu en direct à droite, exports en haut.
// Le dossier lui-même (localStorage), le modèle et les rendus du rapport sont dans core.js, report.js et evidence.js.

// ---------- liste des éléments du dossier ----------
const reportRowsBox = $("#report-rows");
let dragKey = null;

function announce(text) { $("#report-live").textContent = text; }

function dossierChanged() {
  updateReportBtn();
  renderReportRows();
  refreshSummaryDraft();
  showPickConfirmed();
  schedulePreview();
}

function renderReportRows(focus = null) {
  const entries = reportEntries();
  $("#report-rows-count").textContent = entries.length;
  for (const id of ["#report-md", "#report-pdf", "#report-bundle", "#report-json", "#report-json-redacted",
    "#report-csv", "#report-obsidian"]) $(id).disabled = !entries.length;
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
  const head = el("div", "report-row-head");
  const grip = el("span", "report-row-grip");
  grip.setAttribute("aria-hidden", "true");
  grip.textContent = "⠿";
  grip.draggable = true; // seule la poignée se glisse : le texte des champs reste sélectionnable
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
    schedulePreview();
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
      schedulePreview();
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
  schedulePreview();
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
  if (!model.rows.length) {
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

// ---------- démarrage ----------
renderReportRows();
loadReportMeta();
schedulePreview();
termsAccepted.then(async () => {
  await Promise.all([loadReviews(), loadDossier(), loadCaptures()]); // relectures, notes, cadrage, captures (serveur)
  const snap = activeSnapshot();
  if (snap) {
    Object.assign(state, { query: snap.query, historyId: snap.historyId || null, results: snap.results || [] });
    state.shown = dedupResults(state.results);
  }
  $("#rm-notes").value = dossier.notes || "";
  fillFraming();
  renderReportRows();
  refreshSummaryDraft();
  showPickConfirmed();
  schedulePreview();
});

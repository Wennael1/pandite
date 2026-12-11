"use strict";

const timelineFilters = ["target", "source", "type", "order"];
const timelinePageSize = 50;
const dossierCompactGraph = matchMedia("(max-width: 640px)");
let dossierSnapshots = [];
let dossierAnalysisRequest;
let dossierAnalysisEvents = [];
let dossierAnalysisSignals = [];
let timelinePage = 0;
let dossierAnalysisLoading = false;

function dossierOptions(select, options, empty) {
  const previous = select.value;
  select.replaceChildren();
  if (empty) select.add(new Option(empty, ""));
  for (const [value, label] of options) select.add(new Option(label, value));
  if ([...select.options].some((option) => option.value === previous)) select.value = previous;
}

function visibleDossierTimeline() {
  const filters = Object.fromEntries(timelineFilters.map((key) => [key, $(`#timeline-${key}`).value]));
  return filterDossierTimeline(dossierAnalysisEvents, filters);
}

function dossierElementLink(href, label) {
  const link = el("a", null, label);
  link.href = href;
  link.addEventListener("click", openDossierElement);
  return link;
}

function openDossierElement(event) {
  const href = event.currentTarget.getAttribute("href");
  if (!href.startsWith("#dossier-element-") || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
  const row = document.getElementById(href.slice(1));
  if (!row) return;
  event.preventDefault();
  // Le lien reste le point de retour à la fermeture de la fiche.
  openCardDetails(row._result);
}

function renderDossierTimeline() {
  const events = visibleDossierTimeline();
  timelinePage = Math.min(timelinePage, Math.max(0, Math.ceil(events.length / timelinePageSize) - 1));
  const first = timelinePage * timelinePageSize;
  const page = events.slice(first, first + timelinePageSize);
  $("#timeline-status").textContent = events.length
    ? `${first + 1}–${first + page.length} sur ${events.length} événement(s)`
    : "Aucun événement daté pour ces critères.";
  $("#timeline-csv").disabled = dossierAnalysisLoading || !events.length;
  $("#timeline-page").hidden = events.length <= timelinePageSize;
  $("#timeline-previous").disabled = !timelinePage;
  $("#timeline-next").disabled = first + page.length >= events.length;
  $("#timeline-events").replaceChildren(...page.map((event) => {
    const item = el("li");
    const date = el("time", null, event.date);
    date.dateTime = event.date;
    const label = event.href ? dossierElementLink(event.href, event.label) : el("strong", null, event.label);
    const meta = [event.query?.value, event.source, DOSSIER_EVENT_TYPES[event.type], event.confidence].filter(Boolean);
    item.append(date, el("span", "muted", ` · ${event.precision} · `), label, el("div", "muted small-print", meta.join(" · ")));
    return item;
  }));
  updateReportExports();
  schedulePreview();
}

function rebuildDossierTimeline(entries = dossierResultEntries(reportEntries(), dossierSnapshots)) {
  dossierAnalysisEvents = dossierTimeline(entries, { text: dossier.notes, updatedAt: dossier.notes_updated_at }, dossierSnapshots);
  const targets = new Map(), sources = new Map(), types = new Map();
  for (const event of dossierAnalysisEvents) {
    if (event.query?.value) targets.set(dossierTargetKey(event.query), dossierGraphTargetLabel(event.query));
    sources.set(event.source, event.source);
    types.set(event.type, DOSSIER_EVENT_TYPES[event.type]);
  }
  for (const [key, values, empty] of [["target", targets, "Toutes"], ["source", sources, "Toutes"], ["type", types, "Tous"]]) {
    dossierOptions($(`#timeline-${key}`), [...values].sort((a, b) => a[1].localeCompare(b[1], "fr")), empty);
  }
  renderDossierTimeline();
}

function dossierGraphTargetLabel(query) {
  return `${TYPE_LABEL[query.type] || "Cible"} · ${query.value}`;
}

function dossierSignalLabel(signal) {
  return `${signal.kind} · ${signal.value}`;
}

function renderDossierGraph() {
  const graph = $("#dossier-graph"), list = $("#dossier-graph-links");
  const signal = dossierAnalysisSignals[$("#dossier-graph-signal").value];
  $("#dossier-graph-text").hidden = !signal;
  list.replaceChildren();
  graph.replaceChildren();
  if (!signal) return;
  const nodes = [...signal.targets.values()].map((items) => {
    const entries = [...items.values()].sort((a, b) => LEVELS.indexOf(entryLevel(a)) - LEVELS.indexOf(entryLevel(b)));
    const label = dossierGraphTargetLabel(entries[0].query);
    const node = el("li");
    const links = el("ul");
    for (const entry of entries) {
      const row = el("li");
      row.append(dossierElementLink(entry.href, entry.result.platform), ` · ${entry.result.module} · ${entryLevel(entry)}`);
      links.append(row);
    }
    node.append(el("strong", null, label), links);
    list.append(node);
    const first = entries[0];
    return { label, entryLabel: first.result.platform, href: first.href, level: entryLevel(first) };
  });
  const diagram = svg("svg", { class: "dossier-graph-svg",
    role: "group", "aria-label": `Indice partagé · ${dossierSignalLabel(signal)}` }, graph);
  drawDossierSignal(diagram, dossierSignalLabel(signal), nodes, openDossierElement, dossierCompactGraph.matches);
}

function rebuildDossierAnalysis() {
  const entries = dossierResultEntries(reportEntries(), dossierSnapshots);
  rebuildDossierTimeline(entries);
  const previous = dossierAnalysisSignals[$("#dossier-graph-signal").value];
  dossierAnalysisSignals = dossierGraph(entries);
  const select = $("#dossier-graph-signal");
  dossierOptions(select, dossierAnalysisSignals.map((signal, i) => [String(i), dossierSignalLabel(signal)]));
  const same = previous ? dossierAnalysisSignals.findIndex((signal) => signal.kind === previous.kind && signal.value === previous.value) : -1;
  select.selectedIndex = dossierAnalysisSignals.length ? Math.max(0, same) : -1;
  $("#dossier-graph-picker").hidden = !dossierAnalysisSignals.length;
  $("#dossier-graph-status").textContent = dossierAnalysisSignals.length
    ? `${dossierAnalysisSignals.length} indice(s) partagé(s) entre plusieurs cibles.`
    : "Aucun indice partagé entre plusieurs cibles.";
  renderDossierGraph();
}

async function loadDossierAnalysis({ resetFilters = true } = {}) {
  dossierAnalysisRequest?.abort();
  const controller = new AbortController();
  dossierAnalysisRequest = controller;
  if (resetFilters) {
    timelinePage = 0;
    for (const key of ["target", "source", "type"]) $(`#timeline-${key}`).value = "";
  }
  const status = $("#dossier-analysis-status");
  const ids = [...new Set([...(dossier.history_ids || []), ...reportEntries().map((entry) => entry.history_id)])]
    .filter((id) => Number.isSafeInteger(id) && id > 0);
  const linked = new Set(ids);
  dossierSnapshots = resetFilters ? [] : dossierSnapshots.filter((snapshot) => linked.has(snapshot.history_id));
  dossierAnalysisLoading = Boolean(ids.length);
  rebuildDossierAnalysis();
  status.textContent = ids.length ? "Chargement des recherches liées…" : "";
  let unavailable = 0;
  const snapshots = [];
  for (let i = 0; i < ids.length && !controller.signal.aborted; i += 6) {
    const batch = await Promise.all(ids.slice(i, i + 6).map(async (id) => {
      const response = await fetch(`/api/history/${id}/results`, { signal: controller.signal });
      if (!response.ok) throw new Error();
      const snapshot = await response.json();
      if (!Array.isArray(snapshot.results)) throw new Error();
      return { ...snapshot, history_id: id };
    }).map((request) => request.catch(() => null)));
    unavailable += batch.filter((snapshot) => !snapshot).length;
    snapshots.push(...batch.filter(Boolean));
  }
  if (controller.signal.aborted) return;
  dossierSnapshots = snapshots;
  dossierAnalysisLoading = false;
  status.textContent = unavailable ? `${unavailable} recherche(s) liée(s) indisponible(s). Les fiches conservées restent consultables.` : "";
  rebuildDossierAnalysis();
}

function dossierTimelineForReport() {
  return visibleDossierTimeline().map(({ href, ...event }) => event);
}

function redactDossierTimeline(timeline, meta) {
  const rows = dossierResultEntries(reportEntries(), dossierSnapshots);
  const masked = redactExport({ timeline, rows, meta }, { redactKeys: false }).timeline;
  return timeline.map((event, index) => {
    const { label, query, source, url } = masked[index];
    return { ...event, label, query, source, url };
  });
}

for (const key of timelineFilters) {
  $(`#timeline-${key}`).addEventListener("change", () => { timelinePage = 0; renderDossierTimeline(); });
}
for (const [key, direction] of [["previous", -1], ["next", 1]]) {
  $(`#timeline-${key}`).addEventListener("click", () => { timelinePage += direction; renderDossierTimeline(); });
}
$("#dossier-graph-signal").addEventListener("change", renderDossierGraph);
dossierCompactGraph.addEventListener("change", renderDossierGraph);
$("#timeline-csv").addEventListener("click", () => {
  const timeline = $("#report-redacted").checked
    ? redactDossierTimeline(dossierTimelineForReport(), dossier.meta) : visibleDossierTimeline();
  saveBlob(new Blob([dossierTimelineCsv(timeline)], { type: "text/csv;charset=utf-8" }), "chronologie.csv");
});
window.addEventListener("pandite:notes", () => rebuildDossierTimeline());
window.addEventListener("pandite:dossier-history", () => { void loadDossierAnalysis({ resetFilters: false }); });

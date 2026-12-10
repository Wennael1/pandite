"use strict";

function toolsHref(type, value) {
  return `/outils#${new URLSearchParams({ type, q: value || "" })}`;
}

// ---------- recherche (flux NDJSON) ----------
// ---------- recherche par image (IMINT / GEOINT) : app/static/image.js ----------
async function searchImage() {
  const url = $("#q").value.trim();
  const src = state.imgFile && !url ? { file: state.imgFile } : url ? { url } : null;
  if (!src) return fail("Choisissez une image (Fichier, glisser-déposer ou Ctrl+V) ou collez l'adresse d'une image.");
  if (src.url && !/^https?:\/\//i.test(src.url)) return fail("L'adresse de l'image doit commencer par http:// ou https://");
  $("#error").hidden = true;
  $("#go").disabled = true;
  $("#results").hidden = true;
  $("#hero").classList.add("compact");
  try {
    window.imint.render(await window.imint.analyze(src), src);
  } catch (e) {
    fail(e.message);
  } finally {
    $("#go").disabled = false;
  }
}
function pickImage(f) {
  if (!f || !f.type.startsWith("image/")) return;
  state.imgFile = f;
  $("#q").value = "";
  $("#q").placeholder = `${f.name} (${Math.round(f.size / 1024)} Ko) — cliquez sur Rechercher`;
  refreshDetected();
}

async function search(ev, pivot = null) {
  ev?.preventDefault();
  if (!pivot && state.forcedType === "image") return searchImage();
  $("#img-result").hidden = true;
  const q = pivot?.value || $("#q").value.trim();
  if (!q) return;
  if (pivot) { $("#q").value = q; selectType(pivot.type); }
  $("#error").hidden = true;
  $("#go").disabled = true;

  state.abort?.abort(); // annule une éventuelle recherche encore en cours
  const abort = new AbortController();
  cardCache.clear(); // une autre recherche : les cartes gardées ne valent plus
  Object.assign(state, {
    query: null, modules: [], results: [], pivots: [], proposedPivots: [], incomplete: [], done: false,
    cancelled: false, interrupted: false, elapsedFinal: null, historyId: null,
    hypothesis: !!pivot || (state.hypothesis && state.query?.value === q),
    ancestorKeys: pivot?.ancestor_keys || (state.query?.value === q ? state.ancestorKeys : []) || [],
    tabChosen: false, abort, shown: [], t0: performance.now(),
  });
  updateReportBtn(); // le dossier d'enquête est conservé entre les recherches
  clearInterval(state.timer);
  state.activeId = "";
  try { localStorage.removeItem("pandite-active"); } catch {}

  let res;
  try {
    res = await fetch("/api/search/stream", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ query: q, type: pivot?.type || state.forcedType || null,
        modules: selectedModules(), hypothesis: !!state.hypothesis, ancestor_keys: state.ancestorKeys }),
      signal: abort.signal,
    });
  } catch (e) {
    if (state.abort !== abort) return;
    if (e.name === "AbortError") return; // annulée avant même la réponse
    return fail("Serveur injoignable");
  }
  if (state.abort !== abort) return;
  if (!res.ok) {
    let msg = `Erreur ${res.status}`;
    try { const j = await res.json(); if (typeof j.detail === "string") msg = j.detail; } catch {}
    if (res.status === 403) showTerms();
    return fail(msg);
  }

  $("#hero").classList.add("compact");
  $("#results").hidden = false;
  $("#cancel-btn").hidden = false;
  state.timer = setInterval(renderTime, 100);

  try {
    const completed = await readStream(res, (msg) => {
      if (state.abort === abort) handle(msg);
    });
    if (state.abort !== abort) return;
    state.interrupted = !completed && !state.cancelled;
  } catch (e) {
    if (state.abort !== abort) return;
    if (!state.cancelled) state.interrupted = true;
  }
  finish();
}

function cancelSearch() {
  if (state.done) return;
  state.cancelled = true;
  state.abort?.abort(); // interrompt le flux -> le catch de search() appelle finish()
}

// réinitialise tout (dossier de rapport + vue) pour repartir sur une nouvelle analyse
function newAnalysis() {
  if (report.items.size && !confirm("Nouvelle analyse : vider le dossier d'enquête en cours ?")) return;
  report.items.clear();
  try { localStorage.removeItem("pandite-report-items"); } catch {}
  resetDossier();
  updateReportBtn();
  clearSearch();
}

// Revient à l'accueil vierge (clic sur le logo) : la recherche affichée disparaît,
// mais le dossier du rapport et l'historique sont gardés.
function clearSearch() {
  state.abort?.abort();
  cardCache.clear(); // une autre recherche : les cartes gardées ne valent plus
  Object.assign(state, {
    query: null, modules: [], results: [], pivots: [], proposedPivots: [], incomplete: [], shown: [],
    done: false, cancelled: false, interrupted: false, hypothesis: false, tabChosen: false, abort: null, text: "",
  });
  clearInterval(state.timer);
  $("#q").value = "";
  $("#filter").value = "";
  $("#results").hidden = true;
  $("#img-result").hidden = true;
  $("#hero").classList.remove("compact");
  $("#error").hidden = true;
  $("#go").disabled = false;
  $("#cancel-btn").hidden = true;
  selectType(""); // revient sur « Auto » (réinitialise aussi l'image et le détecteur)
  // les recherches gardées restent rouvrables depuis l'écran Historique ; aucune n'est plus affichée ici
  state.activeId = "";
  try { localStorage.removeItem("pandite-active"); } catch {}
  window.scrollTo({ top: 0, behavior: "smooth" });
}

// ---------- recherches gardées dans ce navigateur (pour « Rouvrir » sans relancer) ----------
// La liste qui fait foi est celle du serveur (GET /api/history, écran Historique) : elle donne la date, la cible,
// les compteurs, la durée et l'état annulé, mais pas les résultats complets. Ceux-ci restent ici, dans
// localStorage, rattachés à la recherche du serveur par son id (historyId).
const SNAPSHOTS_KEPT = 20;
function searchId() {
  return state.historyId ? `h${state.historyId}` : `${state.query.type || "auto"}:${state.query.value}:${Date.now()}`;
}

function snapshot() {
  return {
    id: searchId(), value: state.query.value, type: state.query.type, hypothesis: state.hypothesis,
    ancestorKeys: state.ancestorKeys,
    at: new Date().toISOString(), counts: counts(), cancelled: state.cancelled, interrupted: state.interrupted,
    elapsed: state.elapsedFinal != null ? state.elapsedFinal : (performance.now() - state.t0) / 1000,
    query: state.query, results: state.results, modules: state.modules, historyId: state.historyId,
    pivots: state.pivots, proposedPivots: state.proposedPivots, incomplete: state.incomplete,
  };
}

// enregistre la recherche terminée en tête (sans doublon) + la marque active
function pushHistory() {
  if (!state.query) return;
  const snap = snapshot();
  state.activeId = snap.id;
  state.history = [snap, ...state.history.filter((h) => h.id !== snap.id)].slice(0, SNAPSHOTS_KEPT);
  saveHistory();
}

// persiste les recherches ; en cas de quota dépassé, réduit jusqu'à ce que ça passe
function saveHistory() {
  for (let keep = state.history.length; keep >= 0; keep--) {
    try {
      localStorage.setItem("pandite-history", JSON.stringify(state.history.slice(0, keep)));
      localStorage.setItem("pandite-active", state.activeId || "");
      if (keep < state.history.length) state.history = state.history.slice(0, keep);
      return;
    } catch { /* quota : on réduit encore */ }
  }
}

function readSnapshots() {
  try {
    const list = JSON.parse(localStorage.getItem("pandite-history") || "[]");
    for (const snap of list) {
      const results = snap.results || [];
      snap.results = results.filter((r) => !(r.module || "").split(", ").some((source) =>
        excludedSites.get(source.split(" · ")[0])?.includes(r.platform)));
      if (snap.results.length !== results.length) snap.counts = counts(dedupResults(snap.results));
    }
    return { list,
      active: localStorage.getItem("pandite-active") || "" };
  } catch { return { list: [], active: "" }; }
}

// recherche active (celle affichée sur l'écran Enquête), ou null
function activeSnapshot() {
  const { list, active } = readSnapshots();
  return (active && list.find((h) => h.id === active)) || null;
}

// recherche gardée ici qui correspond à une ligne de l'historique du serveur : même id, sinon (recherche
// annulée, sans id) même cible terminée à deux minutes près
function snapshotFor(row, list) {
  const byId = list.find((h) => h.historyId === row.id);
  if (byId) return byId;
  const end = (row.started_at + (row.duration || 0)) * 1000;
  return list.find((h) => !h.historyId && h.value === row.query && (h.type || "") === row.type
    && Math.abs(new Date(h.at).getTime() - end) < 120000) || null;
}

function loadHistory(restore = true) {
  const { list, active } = readSnapshots();
  state.history = list;
  state.activeId = active;
  const snap = restore && active && list.find((h) => h.id === active);
  if (snap) restoreSnapshot(snap);
}

// réaffiche une recherche enregistrée sans relancer les modules
function restoreSnapshot(snap) {
  state.abort?.abort();
  clearInterval(state.timer);
  cardCache.clear(); // une autre recherche : les cartes gardées ne valent plus
  Object.assign(state, {
    query: snap.query, results: snap.results || [], modules: snap.modules || [],
    pivots: snap.pivots || [], proposedPivots: snap.proposedPivots || [], incomplete: snap.incomplete || [], shown: [],
    done: true, hypothesis: !!snap.hypothesis, cancelled: !!snap.cancelled, interrupted: !!snap.interrupted, tabChosen: false, abort: null,
    ancestorKeys: snap.ancestorKeys || [],
    text: "", elapsedFinal: snap.elapsed, activeId: snap.id, historyId: snap.historyId || null,
  });
  $("#q").value = snap.query?.value || "";
  $("#r-query").textContent = (snap.query?.value || "") + (snap.query?.keyword ? ` + ${snap.query.keyword}` : "");
  $("#r-type").textContent = `${TYPE_LABEL[snap.query?.type] || ""} · ${(snap.modules || []).length} module(s)`;
  $("#filter").value = "";
  $("#results").hidden = false;
  $("#img-result").hidden = true;
  $("#hero").classList.add("compact");
  $("#error").hidden = true;
  $("#go").disabled = false;
  $("#export").disabled = false;
  $("#export-csv").disabled = $("#export-obsidian").disabled = false;
  $("#cancel-btn").hidden = true;
  try { localStorage.setItem("pandite-active", state.activeId); } catch {}
  renderTime();
  render();
}

// lit un flux NDJSON ligne par ligne et appelle onMsg(objet) pour chacune
async function readStream(res, onMsg) {
  const reader = res.body.getReader();
  const dec = new TextDecoder();
  let buf = "", completed = false;
  function deliver(line) {
    if (!line.trim()) return;
    const msg = JSON.parse(line);
    if (msg.type === "done") completed = true;
    onMsg(msg);
  }
  try {
    for (;;) {
      const { value, done } = await reader.read();
      if (done) {
        deliver(buf + dec.decode());
        return completed;
      }
      buf += dec.decode(value, { stream: true });
      let i;
      while ((i = buf.indexOf("\n")) >= 0) {
        deliver(buf.slice(0, i));
        buf = buf.slice(i + 1);
      }
    }
  } catch (error) {
    await reader.cancel().catch(() => {});
    throw error;
  } finally {
    reader.releaseLock();
  }
}

// compteur de la barre : modules actifs
function updateModuleCount() {
  if (!allModules.length) return;
  const n = allModules.filter((m) => m.enabled).length;
  const link = $("#module-count"); // lien vers l'écran Modules
  link.textContent = `${n} module${n > 1 ? "s" : ""} actif${n > 1 ? "s" : ""}`;
  link.hidden = false;
}

function handle(msg) {
  if (msg.type === "start") {
    state.query = msg.query;
    state.modules = msg.modules.map((name) => ({ name, status: "running", elapsed: null }));
    $("#r-query").textContent = msg.query.value + (msg.query.keyword ? ` + ${msg.query.keyword}` : "");
    $("#r-type").textContent = `${TYPE_LABEL[msg.query.type]} · ${msg.modules.length} module(s)`;
    scheduleRender();
  } else if (msg.type === "module") {
    const m = state.modules.find((x) => x.name === msg.module);
    if (m) {
      m.elapsed = msg.elapsed;
      m.status = msg.results.some((r) => r.exists === null && r.status_detail !== "action_required") ? "warn" : "ok";
    }
    state.results.push(...msg.results);
    scheduleRender();
  } else if (msg.type === "pivots") {
    // relances : pseudos découverts, lancés sur les modules de pseudo
    state.pivots = msg.pivots;
    state.modules.push(...msg.modules.map((name) => ({ name, status: "running", elapsed: null })));
    scheduleRender();
  } else if (msg.type === "confirm") {
    state.results.push(...(msg.late_results || [])); // fuites corroborées par une autre source
    for (const r of state.results) {
      const c = msg.confirmations[r.data?._id];
      if (c) { r.confirmation = c.level; r.confirmation_reason = c.reason; }
    }
    if (report.items.size) saveReport();
    if (msg.pivots) state.pivots = msg.pivots; // état final des relances, avec compteurs
    state.incomplete = msg.incomplete || [];
    state.proposedPivots = msg.proposed_pivots || [];
    scheduleRender();
  } else if (msg.type === "done") {
    state.elapsedFinal = msg.elapsed;
    state.historyId = msg.history_id || null; // recherche rangée côté serveur : journal d'audit, comparaison
    // éléments ajoutés au dossier pendant la recherche : rattachés à son journal
    for (const it of report.items.values()) {
      if (!it.history_id && it.query?.value === state.query?.value) it.history_id = state.historyId;
    }
    if (report.items.size) saveReport();
  }
}

function finish() {
  state.done = true;
  state.abort = null;
  clearInterval(state.timer);
  renderTime();
  $("#go").disabled = false;
  $("#export").disabled = false;
  $("#export-csv").disabled = $("#export-obsidian").disabled = false;
  $("#cancel-btn").hidden = true;
  $("#bar").classList.add("done");
  if (state.cancelled || state.interrupted) for (const m of state.modules) if (m.status === "running") m.status = "warn";
  const c = counts();
  const p = $("#aria-progress");
  if (p) p.textContent = state.cancelled
    ? "Recherche annulée. Résultats partiels."
    : state.interrupted ? "Flux de recherche interrompu. Résultats partiels."
    : `Recherche terminée : ${c.confirmed} confirmés, ${c.possible} possibles.`;
  render();
  pushHistory(); // garde la recherche dans l'historique (restaurée au rafraîchissement)
}
function fail(msg) {
  $("#error").textContent = msg;
  $("#error").hidden = false;
  const go = $("#go"); // absent hors de l'écran Enquête
  if (go) go.disabled = false;
}

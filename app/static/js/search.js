"use strict";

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
    tabChosen: false, abort, shown: [], t0: performance.now(),
  });
  updateReportBtn(); // le dossier d'enquête est conservé entre les recherches
  clearInterval(state.timer);

  let res;
  try {
    res = await fetch("/api/search/stream", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ query: q, type: pivot?.type || state.forcedType || null,
        modules: selectedModules(), hypothesis: !!state.hypothesis }),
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
  state.abort?.abort();
  report.items.clear();
  try { localStorage.removeItem("pandite-report-items"); } catch {}
  resetDossier();
  updateReportBtn();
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
  state.history = [];
  state.activeId = "";
  try { localStorage.removeItem("pandite-history"); localStorage.removeItem("pandite-active"); } catch {}
  updateHistoryBtn();
  window.scrollTo({ top: 0, behavior: "smooth" });
}

// ---------- historique des recherches (persisté, survit au rafraîchissement) ----------
function searchId() { return `${state.query.type || "auto"}:${state.query.value}`; }

function snapshot() {
  return {
    id: searchId(), value: state.query.value, type: state.query.type, hypothesis: state.hypothesis,
    at: new Date().toISOString(), counts: counts(), cancelled: state.cancelled, interrupted: state.interrupted,
    elapsed: state.elapsedFinal != null ? state.elapsedFinal : (performance.now() - state.t0) / 1000,
    query: state.query, results: state.results, modules: state.modules, historyId: state.historyId,
    pivots: state.pivots, proposedPivots: state.proposedPivots, incomplete: state.incomplete,
  };
}

// enregistre la recherche terminée en tête d'historique (sans doublon) + la marque active
function pushHistory() {
  if (!state.query) return;
  const snap = snapshot();
  state.activeId = snap.id;
  state.history = [snap, ...state.history.filter((h) => h.id !== snap.id)];
  saveHistory();
  updateHistoryBtn();
}

// persiste l'historique ; en cas de quota dépassé, réduit jusqu'à ce que ça passe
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

function loadHistory(restore = true) {
  try {
    state.history = JSON.parse(localStorage.getItem("pandite-history") || "[]");
    state.activeId = localStorage.getItem("pandite-active") || "";
  } catch { state.history = []; }
  updateHistoryBtn();
  if (restore && state.history.length) {
    restoreSnapshot(state.history.find((h) => h.id === state.activeId) || state.history[0]);
  }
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
    text: "", elapsedFinal: snap.elapsed, activeId: snap.id, historyId: snap.historyId || null,
  });
  $("#q").value = snap.query?.value || "";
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
  updateHistoryBtn();
}

function updateHistoryBtn() {
  const n = state.history.length;
  const c = $("#history-count");
  if (c) c.textContent = n;
  const btn = $("#history-btn");
  if (btn) btn.disabled = n === 0;
}

function renderHistory() {
  const box = $("#history-list");
  if (!state.history.length) {
    box.replaceChildren(el("p", "muted", "Aucune recherche dans cette analyse."));
    return;
  }
  box.replaceChildren(...state.history.map((h) => {
    const row = el("div", "history-row" + (h.id === state.activeId ? " active" : ""));
    const main = el("button", "history-main");
    main.type = "button";
    const head = el("div", "history-head");
    head.append(el("span", "history-type", TYPE_LABEL[h.type] || h.type || "Auto"));
    head.append(el("b", null, h.value));
    if (h.cancelled || h.interrupted) head.append(el("span", "history-badge", h.cancelled ? "annulée" : "interrompue"));
    const meta = el("div", "history-meta");
    const c = h.counts || {};
    const when = new Date(h.at).toLocaleString("fr-FR", { dateStyle: "short", timeStyle: "short" });
    meta.textContent = `${c.confirmed || 0} confirmés · ${c.possible || 0} possibles · ${when}`;
    main.append(head, meta);
    main.addEventListener("click", () => { restoreSnapshot(h); $("#history-dialog").close(); });
    const rm = el("button", "history-rm");
    rm.innerHTML = ICON_X;
    rm.type = "button"; rm.title = "Retirer de l'historique"; rm.setAttribute("aria-label", rm.title);
    rm.addEventListener("click", (e) => {
      e.stopPropagation();
      state.history = state.history.filter((x) => x.id !== h.id);
      saveHistory(); updateHistoryBtn(); renderHistory();
    });
    row.append(main, rm);
    return row;
  }));
}

// ---------- comparaison de deux recherches (historique du serveur) ----------
const COMPARE_GROUPS = [
  ["appeared", "Apparus"], ["disappeared", "Disparus (absence constatée)"], ["changed", "Changés"],
  ["unreachable", "Sans réponse cette fois (rien n'est conclu)"], ["not_rerun", "Non relancés"],
];
async function loadCompareChoices() {
  let rows = [];
  try { rows = await (await fetch("/api/history")).json(); } catch {}
  const label = (h) => `${TYPE_LABEL[h.type] || h.type} · ${h.query} · ${new Date(h.started_at * 1000).toLocaleString("fr-FR", { dateStyle: "short", timeStyle: "short" })}`;
  for (const [id, pick] of [["#compare-old", 1], ["#compare-new", 0]]) {
    const sel = $(id);
    sel.replaceChildren(...rows.map((h) => { const o = el("option", null, label(h)); o.value = h.id; return o; }));
    if (rows[pick]) sel.value = rows[pick].id;
  }
  $("#compare-go").disabled = rows.length < 2;
  if (rows.length < 2) $("#compare-out").replaceChildren(el("p", "muted", "Il faut au moins deux recherches dans l'historique du serveur."));
}
async function runCompare() {
  const out = $("#compare-out");
  const p = new URLSearchParams({ old: $("#compare-old").value, new: $("#compare-new").value });
  out.replaceChildren(el("p", "muted", "Comparaison…"));
  let d;
  try {
    const r = await fetch(`/api/history/compare?${p}`);
    d = await r.json();
    if (!r.ok) throw new Error(typeof d.detail === "string" ? d.detail : `erreur ${r.status}`);
  } catch (e) { out.replaceChildren(el("p", "error", `Comparaison impossible : ${e.message}`)); return; }
  const parts = [el("p", "muted", `${d.unchanged} inchangé(s).`)];
  for (const [k, title] of COMPARE_GROUPS) {
    if (!d[k].length) continue;
    parts.push(el("h3", null, `${title} (${d[k].length})`));
    const ul = el("ul");
    for (const o of d[k]) {
      const li = el("li");
      li.append(el("b", null, o.platform));
      if (o.url && safeUrl(o.url)) li.append(" ", valueNode(o.url));
      if (o.cause) li.append(el("span", "muted", ` · ${CAUSE_LABEL[o.cause] || o.cause}`));
      for (const c of o.changes || []) {
        const short = (v) => v == null ? "—" : String(v).length > 40 ? String(v).slice(0, 12) + "…" : String(v);
        li.append(el("span", "muted", ` · ${c.field} : ${short(c.before)} → ${short(c.after)}`));
      }
      ul.append(li);
    }
    parts.push(ul);
  }
  out.replaceChildren(...parts);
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
  $("#module-count").textContent = `${n} module${n > 1 ? "s" : ""} actif${n > 1 ? "s" : ""}`;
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
  $("#go").disabled = false;
}

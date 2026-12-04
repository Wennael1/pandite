"use strict";

const $ = (s) => document.querySelector(s);
const SVG_NS = "http://www.w3.org/2000/svg";
const TYPE_LABEL = { email: "Email", username: "Pseudo", phone: "Téléphone", ip: "IP", domain: "Domaine", name: "Nom", image: "Image" };
const CAUSE_LABEL = {
  timeout: "délai dépassé", blocked: "bloqué par le site (anti-robot)", network: "site injoignable",
  quota: "limite de requêtes", error: "erreur du site", action_required: "action requise",
};

const state = {
  forcedType: "",
  query: null,
  modules: [],
  results: [],
  pivots: [],
  incomplete: [],
  tab: "confirmed",
  tabChosen: false, // l'utilisateur a cliqué un onglet : on ne le change plus automatiquement
  showPossible: false,
  text: "",
  t0: 0,
  timer: null,
  done: false,
  cancelled: false,
  abort: null,
  shown: [], // résultats dédupliqués pour l'affichage (Twitter/X fusionnés, etc.)
  history: [], // recherches de l'analyse en cours (persistées, vidées par « Nouvelle analyse »)
  activeId: "", // id de la recherche actuellement affichée
};

// dossier d'enquête : éléments cochés accumulés à travers TOUTES les recherches
// (pseudo, email, téléphone, domaine, nom, image) pour un rapport corrélé.
// Chaque entrée : clé -> { result, query:{value,type} }. Persisté dans ce navigateur.
const report = { items: new Map() };
function reportKey(r) {
  return r.data?._id ? "id:" + r.data._id : r.url ? "u:" + r.url : "m:" + r.module + "|" + r.platform;
}
function saveReport() {
  try {
    const arr = [...report.items.entries()].map(([k, v]) => [k, v]);
    localStorage.setItem("pandite-report-items", JSON.stringify(arr));
  } catch {}
}
(function loadReport() {
  try {
    const arr = JSON.parse(localStorage.getItem("pandite-report-items") || "[]");
    for (const [k, v] of arr) if (v && v.result) report.items.set(k, v);
  } catch {}
})();

// ---------- détection du type : demandée au serveur (une seule logique, app/core/inputs.py) ----------
let detectTimer = null;
let detectSeq = 0;
function refreshDetected() {
  clearTimeout(detectTimer);
  const v = $("#q").value.trim();
  const out = $("#detected");
  if (state.forcedType === "image") { // pas de détection : fichier ou adresse d'image
    out.textContent = "Image"; out.title = state.imgFile ? state.imgFile.name : "";
    return;
  }
  if (!v) { out.textContent = state.forcedType ? TYPE_LABEL[state.forcedType] : "—"; out.title = ""; return; }
  detectTimer = setTimeout(async () => {
    const seq = ++detectSeq;
    const p = new URLSearchParams({ q: v });
    if (state.forcedType) p.set("type", state.forcedType);
    try {
      const d = await (await fetch(`/api/detect?${p}`)).json();
      if (seq !== detectSeq) return; // réponse périmée : l'utilisateur a continué à taper
      out.textContent = d.type ? TYPE_LABEL[d.type] : "?";
      out.title = d.type ? `${d.value}${d.keyword ? " + " + d.keyword : ""}` : d.error || "";
    } catch { /* serveur injoignable : on garde l'affichage précédent */ }
  }, 150);
}

// ---------- classement (le serveur fournit category, status_detail et confirmation) ----------
const isConfirmed = (r) => (r.confirmation === "confirmé" ? 1 : 0);
const levelRank = (r) => ({ "confirmé": 2, probable: 1 }[r.confirmation] || 0);
const isLink = (r) => r.category === "link" || r.data?.kind === "search_link";

// une seule case par résultat : confirmed | possible | info | links | notfound | action | unknown
function bucket(r) {
  if (isLink(r)) return "links";
  if (r.exists === null) return r.status_detail === "action_required" ? "action" : "unknown";
  if (r.exists === false) return "notfound";
  if (r.category === "info") return "info";
  return levelRank(r) > 0 ? "confirmed" : "possible";
}
const STATUS_TEXT = {
  confirmed: "Trouvé", possible: "Possible", info: "Info", links: "Lien", notfound: "Non trouvé",
  action: "Action requise", unknown: "Sans réponse",
};
const STATUS_CLASS = {
  confirmed: "found", possible: "possible", info: "info", links: "info", notfound: "notfound",
  action: "unknown", unknown: "unknown",
};

// --- fusion des doublons (Twitter = X, etc.) ---
// mêmes plateformes sous des domaines différents
const DOMAIN_ALIASES = {
  "twitter.com": "x.com", "fb.com": "facebook.com", "youtu.be": "youtube.com",
  "bsky.social": "bsky.app", "twitchtracker.com": "twitch.tv",
};
// nom d'affichage préféré pour une plateforme (sinon on garde celui du résultat)
const PLATFORM_NAME = { "x.com": "X (Twitter)" };
function canonDomain(r) {
  const d = domainOf(r); // minuscule + sans www.
  if (!d) return null;
  return DOMAIN_ALIASES[d] || d;
}
function usernameOf(r) {
  const u = r.data?.username;
  if (u) return String(u).toLowerCase();
  if (r.url) {
    try {
      const seg = new URL(r.url).pathname.replace(/\/+$/, "").split("/").filter(Boolean).pop();
      if (seg) return seg.replace(/^@/, "").toLowerCase();
    } catch {}
  }
  return "";
}
// fusionne plusieurs résultats de compte (même plateforme + même pseudo) en une seule carte
function mergeAccounts(rs, dom) {
  const fields = (r) => Object.keys(r.data || {}).filter((k) => !k.startsWith("_")).length;
  const sorted = [...rs].sort((a, b) => levelRank(b) - levelRank(a) || fields(b) - fields(a));
  const rep = sorted[0];
  const data = {};
  for (const r of sorted) for (const [k, v] of Object.entries(r.data || {})) {
    if (!k.startsWith("_") && (data[k] == null || data[k] === "")) data[k] = v;
  }
  const modules = [...new Set(rs.map((r) => r.module.split(" ·")[0].split("(")[0].trim()))];
  const best = sorted.find((r) => r.confirmation) || rep;
  return {
    ...rep,
    platform: PLATFORM_NAME[dom] || rep.platform,
    module: modules.join(", "),
    confirmation: best.confirmation,
    confirmation_reason: best.confirmation_reason,
    data: { ...data, _id: "merge:" + dom + "|" + usernameOf(rep), _sources: modules, _merged: rs.length },
  };
}
// renvoie les résultats avec les comptes en double fusionnés ; le reste intact
function dedupResults(results) {
  const groups = new Map(), others = [];
  for (const r of results) {
    if (r.category !== "account" || !r.exists || bucket(r) === "unknown") { others.push(r); continue; }
    const dom = canonDomain(r), user = usernameOf(r);
    if (!dom || !user) { others.push(r); continue; }
    const key = dom + "|" + user;
    (groups.get(key) || groups.set(key, []).get(key)).push(r);
  }
  const haveDom = new Set([...groups.keys()].map((k) => k.split("|")[0]));
  // retire les cartes « racine » (x.com/ sans pseudo) quand le vrai compte existe déjà
  const cleaned = others.filter((r) => {
    if (r.category !== "account" || !r.exists) return true;
    const dom = canonDomain(r);
    return !(dom && !usernameOf(r) && haveDom.has(dom));
  });
  const merged = [...groups].map(([key, rs]) => rs.length === 1 ? rs[0] : mergeAccounts(rs, key.split("|")[0]));
  return [...cleaned, ...merged];
}

function hue(str) {
  let h = 0;
  for (const c of str) h = (h * 31 + c.charCodeAt(0)) >>> 0;
  return h % 360;
}
function avatarBg(name) {
  const h = hue(name);
  return `linear-gradient(135deg, hsl(${h} 70% 55%), hsl(${(h + 40) % 360} 70% 42%))`;
}
function safeUrl(u) {
  try {
    const p = new URL(u);
    return p.protocol === "http:" || p.protocol === "https:" ? p.href : null;
  } catch { return null; }
}
// ---------- logos ----------
const iconState = {}; // domaine -> "ok" | "fail"
function domainOf(r) {
  let d = r.domain;
  if (!d && r.url) { try { d = new URL(r.url).hostname; } catch {} }
  return d ? d.toLowerCase().replace(/^www\./, "") : null;
}
const iconUrl = (d) => `/api/icon/${encodeURIComponent(d)}`;

function fillAvatar(av, r) {
  av.textContent = r.platform.replace(/^(www\.|dns )/i, "").charAt(0);
  av.style.background = avatarBg(r.platform);
  // logos seulement pour ce qui est trouvé : inutile de télécharger ceux des sites absents
  if (!["confirmed", "possible", "info", "links"].includes(bucket(r))) return;
  const d = domainOf(r);
  if (!d || iconState[d] === "fail") return;
  const img = new Image();
  img.alt = "";
  img.decoding = "async";
  const show = () => { av.textContent = ""; av.style.background = ""; av.classList.add("has-img"); av.append(img); };
  img.onload = () => { iconState[d] = "ok"; show(); };
  img.onerror = () => { iconState[d] = "fail"; };
  img.src = iconUrl(d);
  if (iconState[d] === "ok") show(); // déjà en cache navigateur : pas de clignotement
}

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text != null) e.textContent = text;
  return e;
}

// ---------- recherche (flux NDJSON) ----------
// ---------- recherche par image (IMINT / GEOINT) : app/static/image.js ----------
async function searchImage() {
  const url = $("#q").value.trim();
  const src = state.imgFile && !url ? { file: state.imgFile } : url ? { url } : null;
  if (!src) return fail("Choisissez une image (📎 Fichier, glisser-déposer ou Ctrl+V) ou collez l'adresse d'une image.");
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

async function search(ev) {
  ev?.preventDefault();
  if (state.forcedType === "image") return searchImage();
  $("#img-result").hidden = true;
  const q = $("#q").value.trim();
  if (!q) return;
  $("#error").hidden = true;
  $("#go").disabled = true;

  state.abort?.abort(); // annule une éventuelle recherche encore en cours
  const abort = new AbortController();
  Object.assign(state, {
    query: null, modules: [], results: [], pivots: [], incomplete: [], done: false, cancelled: false,
    tabChosen: false, abort, shown: [], t0: performance.now(),
  });
  updateReportBtn(); // le dossier d'enquête est conservé entre les recherches
  clearInterval(state.timer);

  let res;
  try {
    res = await fetch("/api/search/stream", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ query: q, type: state.forcedType || null, modules: selectedModules() }),
      signal: abort.signal,
    });
  } catch (e) {
    if (e.name === "AbortError") return; // annulée avant même la réponse
    return fail("Serveur injoignable");
  }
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
    await readStream(res, handle);
  } catch (e) {
    if (e.name === "AbortError") state.cancelled = true;
    else { state.cancelled = true; } // flux interrompu : on finalise proprement avec le partiel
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
  updateReportBtn();
  Object.assign(state, {
    query: null, modules: [], results: [], pivots: [], incomplete: [], shown: [],
    done: false, cancelled: false, tabChosen: false, abort: null, text: "",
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
    id: searchId(), value: state.query.value, type: state.query.type,
    at: new Date().toISOString(), counts: counts(), cancelled: state.cancelled,
    elapsed: state.elapsedFinal != null ? state.elapsedFinal : (performance.now() - state.t0) / 1000,
    query: state.query, results: state.results, modules: state.modules,
    pivots: state.pivots, incomplete: state.incomplete,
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
  Object.assign(state, {
    query: snap.query, results: snap.results || [], modules: snap.modules || [],
    pivots: snap.pivots || [], incomplete: snap.incomplete || [], shown: [],
    done: true, cancelled: !!snap.cancelled, tabChosen: false, abort: null,
    text: "", elapsedFinal: snap.elapsed, activeId: snap.id,
  });
  $("#q").value = snap.query?.value || "";
  $("#filter").value = "";
  $("#results").hidden = false;
  $("#img-result").hidden = true;
  $("#hero").classList.add("compact");
  $("#error").hidden = true;
  $("#go").disabled = false;
  $("#export").disabled = false;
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
    if (h.cancelled) head.append(el("span", "history-badge", "annulée"));
    const meta = el("div", "history-meta");
    const c = h.counts || {};
    const when = new Date(h.at).toLocaleString("fr-FR", { dateStyle: "short", timeStyle: "short" });
    meta.textContent = `${c.confirmed || 0} confirmés · ${c.possible || 0} possibles · ${when}`;
    main.append(head, meta);
    main.addEventListener("click", () => { restoreSnapshot(h); $("#history-dialog").close(); });
    const rm = el("button", "history-rm", "✕");
    rm.type = "button"; rm.title = "Retirer de l'historique";
    rm.addEventListener("click", (e) => {
      e.stopPropagation();
      state.history = state.history.filter((x) => x.id !== h.id);
      saveHistory(); updateHistoryBtn(); renderHistory();
    });
    row.append(main, rm);
    return row;
  }));
}

// lit un flux NDJSON ligne par ligne et appelle onMsg(objet) pour chacune
async function readStream(res, onMsg) {
  const reader = res.body.getReader();
  const dec = new TextDecoder();
  let buf = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += dec.decode(value, { stream: true });
    let i;
    while ((i = buf.indexOf("\n")) >= 0) {
      const line = buf.slice(0, i).trim();
      buf = buf.slice(i + 1);
      if (line) onMsg(JSON.parse(line));
    }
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
    render();
  } else if (msg.type === "module") {
    const m = state.modules.find((x) => x.name === msg.module);
    if (m) {
      m.elapsed = msg.elapsed;
      m.status = msg.results.some((r) => r.exists === null && r.status_detail !== "action_required") ? "warn" : "ok";
    }
    state.results.push(...msg.results);
    render();
  } else if (msg.type === "pivots") {
    // relances : pseudos découverts, lancés sur les modules de pseudo
    state.pivots = msg.pivots;
    state.modules.push(...msg.modules.map((name) => ({ name, status: "running", elapsed: null })));
    render();
  } else if (msg.type === "confirm") {
    state.results.push(...(msg.late_results || [])); // fuites corroborées par une autre source
    for (const r of state.results) {
      const c = msg.confirmations[r.data?._id];
      if (c) { r.confirmation = c.level; r.confirmation_reason = c.reason; }
    }
    if (msg.pivots) state.pivots = msg.pivots; // état final des relances, avec compteurs
    state.incomplete = msg.incomplete || [];
    render();
  } else if (msg.type === "done") {
    state.elapsedFinal = msg.elapsed;
  }
}

function finish() {
  state.done = true;
  state.abort = null;
  clearInterval(state.timer);
  renderTime();
  $("#go").disabled = false;
  $("#export").disabled = false;
  $("#cancel-btn").hidden = true;
  $("#bar").classList.add("done");
  if (state.cancelled) for (const m of state.modules) if (m.status === "running") m.status = "warn";
  const c = counts();
  const p = $("#aria-progress");
  if (p) p.textContent = state.cancelled
    ? "Recherche annulée. Résultats partiels."
    : `Recherche terminée : ${c.confirmed} confirmés, ${c.possible} possibles.`;
  render();
  pushHistory(); // garde la recherche dans l'historique (restaurée au rafraîchissement)
}
function fail(msg) {
  $("#error").textContent = msg;
  $("#error").hidden = false;
  $("#go").disabled = false;
}

// ---------- rendu ----------
function counts() {
  const c = { confirmed: 0, probable: 0, possible: 0, info: 0, links: 0, notfound: 0, action: 0, unknown: 0 };
  for (const r of state.shown) {
    const b = bucket(r);
    c[b]++;
    if (b === "confirmed" && r.confirmation === "probable") c.probable++;
  }
  return c;
}

function defaultTab(c) {
  const t = state.query?.type;
  if (t === "name") return "links";
  if (["phone", "domain", "ip"].includes(t) && c.info) return "info";
  if (c.confirmed) return "confirmed";
  if (c.possible) return "possible";
  return state.done ? "all" : "confirmed";
}

function render() {
  state.shown = dedupResults(state.results);
  const c = counts();
  if (!state.tabChosen) state.tab = defaultTab(c);
  $("#s-found").textContent = c.confirmed;
  $("#s-found-label").textContent = c.probable ? `Confirmés · dont ${c.probable} probable${c.probable > 1 ? "s" : ""}` : "Confirmés";
  $("#s-possible").textContent = c.possible;
  $("#s-notfound").textContent = c.notfound;
  $("#s-unknown").textContent = c.unknown; // liens et actions ne sont pas des échecs

  const total = state.modules.length || 1;
  const finished = state.modules.filter((m) => m.status !== "running").length;
  $("#bar").style.width = `${(finished / total) * 100}%`;
  $("#bar").classList.toggle("done", state.done);
  $("#s-progress").textContent = `Modules ${finished}/${state.modules.length}`;

  renderModules();
  renderNotices();
  renderPivots();
  renderProfile();
  renderTabs(c);
  renderCards();
  renderGraph();
}

function renderTime() {
  const s = state.done && state.elapsedFinal != null ? state.elapsedFinal : (performance.now() - state.t0) / 1000;
  $("#s-time").textContent = `${s.toFixed(1)}s`;
}

function renderModules() {
  const row = $("#modules-row");
  row.replaceChildren(...state.modules.map((m) => {
    const c = el("span", `mod-chip ${m.status}`, m.name);
    if (m.elapsed != null) c.append(el("span", "t", `${m.elapsed.toFixed(1)}s`));
    return c;
  }));
}

// actions à faire (connexion Google…) et sources clés en échec, au-dessus des résultats
function renderNotices() {
  const actions = state.shown.filter((r) => bucket(r) === "action");
  const box = $("#actions");
  box.hidden = !actions.length;
  box.replaceChildren(...actions.map((r) => {
    const line = el("div", "notice-line");
    line.append(el("span", null, `${r.platform} : ${r.error || "action requise"}`));
    const url = r.url && (r.url.startsWith("/") ? r.url : safeUrl(r.url));
    if (url) { const a = el("a", "go small", "Se connecter"); a.href = url; line.append(a); }
    return line;
  }));
  const inc = $("#incomplete");
  if (state.cancelled) {
    inc.hidden = false;
    $("#incomplete-text").textContent = "Recherche annulée. Résultats partiels affichés — relancez pour une enquête complète.";
  } else {
    inc.hidden = !state.incomplete.length;
    $("#incomplete-text").textContent = state.incomplete.length
      ? `Sources clés en échec : ${state.incomplete.join(", ")}. Des relances de pseudos ont pu être perdues.` : "";
  }
}

function renderPivots() {
  const box = $("#pivots");
  box.hidden = !state.pivots.length;
  if (!state.pivots.length) return;
  box.replaceChildren(el("span", "pivots-title", "Pseudos relancés :"), ...state.pivots.map((p) => {
    const chip = el("span", `pivot-chip${p.strong ? "" : " guess"}${p.status === "error" ? " failed" : ""}`);
    chip.append(el("b", null, p.value));
    const n = p.counts ? ` · ${p.counts.found} trouvé${p.counts.found > 1 ? "s" : ""} / ${p.counts.total}` : "";
    chip.append(el("span", null, ` ${p.strong ? "" : "(supposition) "}${p.source}${n}`));
    if (p.status === "error") chip.title = p.error || "erreur";
    return chip;
  }));
}

// ---------- fiche personne : uniquement ce qui vient de résultats confirmés (probables marqués) ----------
const NAME_KEYS = ["display_name", "name", "fullname", "full_name"];
const FACT_KEYS = { location: "Lieu", current_location: "Lieu", company: "Entreprise", job_title: "Fonction",
  pronouns: "Pronoms", about: "À propos", bio: "Bio" };
const PHOTO_KEYS = ["avatar", "profile_photo", "image", "photo"];
const LINK_KEYS = { maps_reviews: "Avis Google Maps", calendar_url: "Agenda public", maps_photos: "Photos Google Maps" };

function buildProfile() {
  const facts = new Map(); // libellé -> Map(valeur -> {sources, probable})
  const add = (label, value, r) => {
    if (value == null || value === "" || typeof value === "object") return;
    const v = String(value).trim();
    if (!v) return;
    if (!facts.has(label)) facts.set(label, new Map());
    const m = facts.get(label);
    const cur = m.get(v) || { sources: new Set(), probable: true };
    cur.sources.add(r.module.split(" ·")[0]);
    if (r.confirmation === "confirmé") cur.probable = false;
    m.set(v, cur);
  };
  let photo = null;
  const accounts = [];
  for (const r of state.shown) {
    if (!r.exists || levelRank(r) === 0 || r.category !== "account") continue;
    const d = r.data || {};
    NAME_KEYS.forEach((k) => add("Nom", d[k], r));
    Object.entries(FACT_KEYS).forEach(([k, label]) => add(label, d[k], r));
    Object.entries(LINK_KEYS).forEach(([k, label]) => d[k] && add(label, d[k], r));
    if (d.username) add("Pseudos", d.username, r);
    if (!photo && r.confirmation === "confirmé") photo = PHOTO_KEYS.map((k) => d[k]).find((u) => u && safeUrl(u));
    if (r.url && safeUrl(r.url) && !accounts.some((a) => a.url === r.url)) accounts.push(r); // sans doublon
  }
  return { facts, photo, accounts };
}

function renderProfile() {
  const box = $("#profile");
  const { facts, photo, accounts } = buildProfile();
  const names = facts.get("Nom");
  if (!facts.size && !accounts.length) { box.hidden = true; return; }
  box.hidden = false;
  const ph = $("#p-photo");
  ph.replaceChildren();
  if (photo) { const img = new Image(); img.src = photo; img.alt = ""; img.referrerPolicy = "no-referrer"; ph.append(img); }
  ph.hidden = !photo;
  $("#p-name").textContent = names ? [...names.keys()][0] : state.query?.value || "";
  const dl = $("#p-facts");
  dl.replaceChildren();
  for (const [label, values] of facts) {
    if (label === "Nom" && values.size === 1) continue;
    dl.append(el("dt", null, label));
    const dd = el("dd");
    [...values].forEach(([v, info], i) => {
      if (i) dd.append(document.createTextNode(" · "));
      dd.append(valueNode(v));
      dd.append(el("span", "src", ` (${[...info.sources].join(", ")}${info.probable ? ", à vérifier" : ""})`));
    });
    dl.append(dd);
  }
  if (accounts.length) {
    dl.append(el("dt", null, "Comptes"));
    const dd = el("dd");
    accounts.forEach((r, i) => {
      if (i) dd.append(document.createTextNode(" · "));
      const a = el("a", "link", r.platform);
      a.href = safeUrl(r.url); a.target = "_blank"; a.rel = "noopener noreferrer";
      if (r.confirmation === "probable") a.title = "probable : à vérifier";
      dd.append(a);
    });
    dl.append(dd);
  }
}

function renderTabs(c) {
  const n = { confirmed: c.confirmed, possible: c.possible, info: c.info, links: c.links, notfound: c.notfound,
    all: state.shown.length };
  for (const b of document.querySelectorAll(".tab")) {
    const f = b.dataset.filter;
    b.classList.toggle("active", f === state.tab);
    b.setAttribute("aria-selected", f === state.tab ? "true" : "false");
    b.hidden = f !== "all" && f !== state.tab && !n[f]; // onglets vides masqués
    let s = b.querySelector(".c");
    if (!s) { s = el("span", "c"); b.append(s); }
    s.textContent = n[f];
  }
}

function matchesText(r) {
  const t = state.text.toLowerCase();
  return !t || `${r.platform} ${r.module} ${r.url || ""}`.toLowerCase().includes(t);
}

function visibleResults() {
  const order = { action: 0, confirmed: 1, possible: 2, info: 3, links: 4, notfound: 5 };
  return state.shown
    .filter((r) => bucket(r) !== "unknown") // les sans-réponse sont regroupés à part
    .filter((r) => state.tab === "all" ? true : bucket(r) === state.tab)
    .filter(matchesText)
    .sort((a, b) => order[bucket(a)] - order[bucket(b)] || levelRank(b) - levelRank(a)
      || a.platform.localeCompare(b.platform));
}

// objet -> « clé : valeur · clé : valeur » (champs vides omis) plutôt que du JSON brut
function fmtValue(v) {
  if (v === null || typeof v !== "object") return String(v);
  if (Array.isArray(v)) return v.map(fmtValue).join(", ");
  return Object.entries(v)
    .filter(([, x]) => x !== null && x !== "" && !(Array.isArray(x) && !x.length))
    .map(([k, x]) => `${k} : ${fmtValue(x)}`).join(" · ");
}

// une adresse web devient un lien cliquable (ouvert dans un nouvel onglet), le reste du texte
function valueNode(v) {
  const url = typeof v === "string" && /^https?:\/\//i.test(v) ? safeUrl(v) : null;
  if (!url) return document.createTextNode(fmtValue(v));
  const a = el("a", "link", url);
  a.href = url;
  a.target = "_blank";
  a.rel = "noopener noreferrer";
  return a;
}

// libellés lisibles des champs ; une clé absente s'affiche telle quelle
const FIELD_LABEL = {
  domain: "Domaine", ip: "IP", ports: "Ports ouverts", technologies: "Technologies",
  vulnerabilites_connues: "Vulnérabilités connues (CVE)", tags: "Étiquettes", anonymisation: "Anonymisation",
  sites_sur_cette_ip: "Sites sur cette IP", exemples_de_voisins: "Autres sites sur la même IP",
  noms_d_hote: "Noms d'hôte", domaines_lies: "Domaines liés", exemples_de_domaines_lies: "Exemples de domaines liés",
  whois: "WHOIS", scan_netlas: "Date du scan Netlas", sources: "Sources", resolved_from: "Résolu depuis",
  premiere_capture: "Première capture", derniere_capture: "Dernière capture", annees_archivees: "Années archivées",
  periodes: "Ce qu'était le site", captures: "Captures archivées", note: "À noter", count: "Nombre",
  subdomains: "Sous-domaines", subdomain_count: "Sous-domaines", total_certs: "Certificats", recent_certs: "Derniers certificats",
  mx: "MX (courrier)", a: "A (IPv4)", aaaa: "AAAA (IPv6)", ns: "Serveurs DNS", soa: "SOA", txt: "TXT", spf: "SPF", dmarc: "DMARC",
  caa: "CAA", cname: "CNAME", ptr: "Reverse DNS", country: "Pays", region: "Région", city: "Ville", isp: "FAI",
  org: "Organisation", asn: "ASN", timezone: "Fuseau",
  // RDAP / WHOIS
  registrar: "Registrar", creation: "Création", expiration: "Expiration", modification: "Dernière modification",
  age: "Âge du domaine", age_jours: "Âge (jours)", alerte: "Alerte", statuts: "Statuts",
  organisation: "Organisation titulaire", titulaire: "Titulaire", titulaire_masque: "Titulaire masqué",
  owner_kind: "Type de titulaire", email_titulaire: "Email du titulaire",
  contact_abuse_registrar: "Abuse du registrar", contact_abuse: "Contact abuse", netname: "Nom du réseau",
  bloc: "Bloc CIDR", plage: "Plage d'adresses", type_allocation: "Type d'allocation", handle: "Identifiant registre",
  // téléphone
  international: "International", national: "National", e164: "E.164", zone: "Zone", line_type: "Type de ligne",
  timezones: "Fuseaux", is_example: "Numéro d'exemple", operateur_origine: "Opérateur d'origine (avant portabilité)",
  numero: "Numéro", attribue: "Attribué (ARCEP)", operateur_attributaire: "Attributaire de la tranche (avant portabilité)",
  code: "Code opérateur", tranche: "Tranche", date_attribution: "Date d'attribution", territoire: "Territoire",
  type: "Type", virtuel: "Numéro virtuel / d'application", donnees_du: "Données ARCEP du", donnees_perimees: "Données périmées",
  // recon de domaine
  actifs: "Sous-domaines actifs", morts: "Sous-domaines morts", sensibles: "Sous-domaines sensibles",
  non_resolus: "Non résolus", wildcard: "Wildcard DNS", takeover: "Candidats au takeover",
  services_tiers: "Services tiers (CNAME)", server: "Serveur", waf_cdn: "WAF / CDN",
  en_tetes_securite: "En-têtes de sécurité", en_tetes_manquants: "En-têtes de sécurité manquants",
  redirections: "Redirections", title: "Titre", robots: "robots.txt", security_txt: "security.txt", sitemap: "Sitemap",
  // email / pseudo / nom
  fingerprint: "Empreinte", created: "Créée le", uids: "Identités de la clé", revoked: "Révoquée",
  exposed_categories: "Données exposées", timeline: "Fuites par année", sectors: "Secteurs", pastes: "Pastes",
  breaches: "Fuites", entreprises: "Entreprises", naissance: "Naissance (mois/année)", score: "Score",
  criteria: "Critères", rang: "Rang", fullname: "Nom complet", bio: "Bio", location: "Localisation",
};

function renderData(dl, data) {
  for (const [k, v] of Object.entries(data || {})) {
    if (k.startsWith("_")) continue; // champs internes (identifiant de résultat…)
    if (v == null || v === "" || (Array.isArray(v) && !v.length)) continue;
    dl.append(el("dt", null, FIELD_LABEL[k] || k));
    const dd = el("dd");
    if (Array.isArray(v)) {
      const ul = el("ul");
      v.forEach((x) => { const li = el("li"); li.append(valueNode(x)); ul.append(li); });
      dd.append(ul);
    } else {
      dd.append(valueNode(v));
    }
    dl.append(dd);
  }
}

function cardId(r) { return r.data?._id ? `card-${r.data._id}` : `card-${r.module}-${r.platform}`.replace(/[^\w-]/g, "_"); }

function renderCards() {
  const tpl = $("#card-tpl");
  const list = visibleResults();
  $("#cards").replaceChildren(...list.map((r) => {
    const node = tpl.content.firstElementChild.cloneNode(true);
    const b = bucket(r);
    node.id = cardId(r);
    fillAvatar(node.querySelector(".avatar"), r);
    node.querySelector(".platform").textContent = r.platform;
    node.querySelector(".module").textContent = r.module;
    const s = node.querySelector(".status");
    s.textContent = b === "confirmed" && r.confirmation === "probable" ? "Probable" : STATUS_TEXT[b];
    s.classList.add(STATUS_CLASS[b]);
    const url = r.url && safeUrl(r.url);
    if (url) { const a = node.querySelector(".link"); a.href = url; a.textContent = url; }
    renderData(node.querySelector(".data"), r.data);
    node.querySelector(".err").textContent = r.error || "";
    node.querySelector(".login-btn").hidden = b !== "action";
    node.querySelector(".via").textContent = r.via ? `via ${r.via}` : "";
    const cf = node.querySelector(".confirm");
    cf.textContent = r.exists && r.confirmation && r.category === "account"
      ? `${r.confirmation}${r.confirmation_reason ? " · " + r.confirmation_reason : ""}` : "";
    cf.classList.toggle("ok", isConfirmed(r) === 1);
    cf.classList.toggle("probable", r.confirmation === "probable");
    const pick = node.querySelector(".pick");
    if (pick) {
      const key = reportKey(r);
      pick.checked = report.items.has(key);
      node.classList.toggle("picked", pick.checked);
      pick.addEventListener("click", (e) => e.stopPropagation());
      pick.addEventListener("change", () => {
        if (pick.checked) addToReport(r); else report.items.delete(key);
        node.classList.toggle("picked", pick.checked);
        updateReportBtn(); saveReport();
      });
    }
    return node;
  }));
  renderUnknownGroups();

  const empty = $("#empty");
  empty.hidden = list.length > 0;
  if (!list.length) {
    empty.textContent = !state.done ? "Recherche en cours…"
      : state.tab === "confirmed" ? "Aucun compte confirmé. Regardez les onglets « Possibles » et « Tous »."
      : "Aucun résultat.";
  }
}

// sans-réponse : repliés par module et par cause, en bas de « Tous » (ils ne noient plus la liste)
function renderUnknownGroups() {
  const box = $("#unknown-groups");
  const unknown = state.shown.filter((r) => bucket(r) === "unknown" && matchesText(r));
  box.hidden = state.tab !== "all" || !unknown.length;
  if (box.hidden) { box.replaceChildren(); return; }
  const groups = new Map();
  for (const r of unknown) {
    const key = `${r.module.split(" ·")[0]}|${r.status_detail || "error"}`;
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(r);
  }
  box.replaceChildren(el("h3", null, `Sans réponse (${unknown.length})`), ...[...groups].sort((a, b) => b[1].length - a[1].length)
    .map(([key, rs]) => {
      const [mod, cause] = key.split("|");
      const d = el("details", "ugroup");
      d.append(el("summary", null, `${mod} · ${CAUSE_LABEL[cause] || cause} · ${rs.length}`));
      const ul = el("ul");
      rs.sort((a, b) => a.platform.localeCompare(b.platform)).forEach((r) => {
        const li = el("li");
        li.append(el("b", null, r.platform));
        if (r.error) li.append(el("span", "uerr", ` — ${r.error}`));
        ul.append(li);
      });
      d.append(ul);
      return d;
    }));
}

// ---------- graphe en étoile ----------
function svg(tag, attrs, parent) {
  const e = document.createElementNS(SVG_NS, tag);
  for (const [k, v] of Object.entries(attrs || {})) e.setAttribute(k, v);
  if (parent) parent.append(e);
  return e;
}
function trunc(s, n) { return s.length > n ? s.slice(0, n - 1) + "…" : s; }

// dessine le pastille d'un compte (logo du site, ou couleur de repli) + libellé
function drawAccountNode(parent, r, x, y, angle, showLabel) {
  const node = svg("g", { class: `g-node${bucket(r) === "possible" ? " maybe" : ""}`, tabindex: 0 }, parent);
  const color = `hsl(${hue(r.platform)} 70% 55%)`;
  const d = domainOf(r);
  const withLogo = d && iconState[d] !== "fail";
  const dot = svg("circle", { cx: x, cy: y, r: 14, fill: withLogo ? "#fff" : color }, node);
  if (withLogo) {
    const img = svg("image", { href: iconUrl(d), x: x - 9, y: y - 9, width: 18, height: 18 }, node);
    img.addEventListener("error", () => { iconState[d] = "fail"; img.remove(); dot.setAttribute("fill", color); });
  }
  svg("title", {}, node).textContent = `${r.platform} (${r.module})${r.confirmation ? " · " + r.confirmation : ""}`;
  if (showLabel) {
    const right = Math.cos(angle) >= 0;
    const t = svg("text", { x: x + (right ? 19 : -19), y: y + 4, "text-anchor": right ? "start" : "end" }, node);
    t.textContent = trunc(r.platform, 16);
  }
  node.addEventListener("click", () => focusCard(r));
}

// libellé court d'un pivot : « pseudo jdupont (début…) » -> « jdupont »
function pivotLabel(via) {
  return via.replace(/^\s*\w+\s+/, "").replace(/\s*\(.*$/, "").trim() || via;
}

// graphe de PIVOT : centre = cible, puis les pseudos pivotés, puis les comptes de chacun.
// Montre comment l'enquête a rebondi (c'est là son intérêt, pas une simple étoile).
function renderGraph() {
  const g = $("#graph");
  g.replaceChildren();
  const C = 300, TAU = Math.PI * 2;

  // comptes seulement (pas les infos d'infrastructure) ; les possibles sur demande
  const found = state.shown.filter((r) => bucket(r) === "confirmed" || (state.showPossible && bucket(r) === "possible"));

  // regroupe par pivot : via -> comptes ; sans via = rattaché direct à la cible
  const direct = [], hubs = new Map();
  for (const r of found) {
    const v = (r.via || "").trim();
    if (v) (hubs.get(v) || hubs.set(v, []).get(v)).push(r);
    else direct.push(r);
  }

  const edges = svg("g", {}, g);
  const nodes = svg("g", {}, g);
  const hasPivots = hubs.size > 0;
  const showLabels = found.length <= 28;

  // items de 1er niveau avec un poids angulaire (un hub occupe un secteur proportionnel à ses comptes)
  const top = [
    ...direct.map((r) => ({ kind: "acct", r, weight: 1 })),
    ...[...hubs].map(([via, rs]) => ({ kind: "hub", via, rs, weight: Math.max(1.5, rs.length) })),
  ];
  const totalW = top.reduce((s, t) => s + t.weight, 0) || 1;
  const rLeaf = hasPivots ? 120 : 175;  // comptes directs
  const rHub = 120;                      // pseudos pivotés
  const rChild = 232;                    // comptes sous un pivot

  let acc = 0;
  for (const t of top) {
    const a0 = (acc / totalW) * TAU - Math.PI / 2;
    const a1 = ((acc + t.weight) / totalW) * TAU - Math.PI / 2;
    const aMid = (a0 + a1) / 2;
    acc += t.weight;

    if (t.kind === "acct") {
      const x = C + Math.cos(aMid) * rLeaf, y = C + Math.sin(aMid) * rLeaf;
      svg("line", { class: "g-edge", x1: C, y1: C, x2: x, y2: y }, edges);
      drawAccountNode(nodes, t.r, x, y, aMid, showLabels);
    } else {
      const hx = C + Math.cos(aMid) * rHub, hy = C + Math.sin(aMid) * rHub;
      svg("line", { class: "g-edge pivot", x1: C, y1: C, x2: hx, y2: hy }, edges);
      const hub = svg("g", { class: "g-hub", tabindex: 0 }, nodes);
      svg("circle", { cx: hx, cy: hy, r: 11 }, hub);
      svg("title", {}, hub).textContent = `Pivot : ${t.via} — ${t.rs.length} compte(s)`;
      const hr = Math.cos(aMid) >= 0;
      const ht = svg("text", { x: hx + (hr ? 16 : -16), y: hy + 4, "text-anchor": hr ? "start" : "end" }, hub);
      ht.textContent = trunc(pivotLabel(t.via), 16);
      const rs = t.rs, pad = (a1 - a0) * 0.12;
      rs.forEach((r, i) => {
        const aa = rs.length === 1 ? aMid : a0 + pad + (a1 - a0 - 2 * pad) * (i / (rs.length - 1));
        const cx = C + Math.cos(aa) * rChild, cy = C + Math.sin(aa) * rChild;
        svg("line", { class: "g-edge", x1: hx, y1: hy, x2: cx, y2: cy }, edges);
        drawAccountNode(nodes, r, cx, cy, aa, showLabels && rs.length <= 12);
      });
    }
  }

  const center = svg("g", { class: "g-center" }, g);
  svg("circle", { cx: C, cy: C, r: 46 }, center);
  const label = state.query ? state.query.value : "";
  const t = svg("text", { x: C, y: C + 4, "text-anchor": "middle" }, center);
  t.textContent = trunc(label, 16);
  svg("title", {}, center).textContent = label;

  if (!found.length) {
    const e = svg("text", { class: "g-empty", x: C, y: C + 90, "text-anchor": "middle" }, g);
    e.textContent = state.done ? "Aucun compte confirmé" : "En attente des résultats…";
  }
}

function focusCard(r) {
  if (state.tab !== "all" && bucket(r) !== state.tab) { state.tab = bucket(r); state.tabChosen = true; render(); }
  const c = document.getElementById(cardId(r));
  if (!c) return;
  c.scrollIntoView({ behavior: "smooth", block: "center" });
  c.classList.add("flash");
  setTimeout(() => c.classList.remove("flash"), 1200);
}

// ---------- export ----------
function exportJson() {
  const payload = {
    query: state.query,
    generated_at: new Date().toISOString(),
    modules: state.modules,
    pivots: state.pivots,
    incomplete: state.incomplete,
    results: state.results,
  };
  const blob = new Blob([JSON.stringify(payload, null, 2)], { type: "application/json" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  const safe = (state.query?.value || "resultats").replace(/[^\w.@+-]/g, "_");
  a.download = `osint-${safe}-${new Date().toISOString().slice(0, 19).replace(/[:T]/g, "-")}.json`;
  a.click();
  URL.revokeObjectURL(a.href);
}

// ---------- rapport (côté navigateur, rien n'est envoyé ailleurs) ----------
const LEVELS = [
  "1 — Confirmée", "2 — Probablement vraie", "3 — Possiblement vraie",
  "4 — Douteuse", "Trace / archive", "Info",
];
function defaultLevel(r) {
  if (r.category === "info") return "Info";
  const b = bucket(r);
  if (b === "confirmed") return r.confirmation === "probable" ? "2 — Probablement vraie" : "1 — Confirmée";
  if (b === "notfound") return "Trace / archive";
  return "3 — Possiblement vraie";
}
function defaultEvidence(r) {
  return r.confirmation_reason || (r.via ? "via " + r.via : "") || "";
}
function addToReport(r) {
  const q = state.query ? { value: state.query.value, type: state.query.type } : null;
  report.items.set(reportKey(r), { result: r, query: q });
}
function reportEntries() {
  return [...report.items.values()];
}
function updateReportBtn() {
  const n = report.items.size;
  const c = $("#report-count");
  if (c) c.textContent = n;
  const btn = $("#report-btn");
  if (btn) btn.disabled = n === 0;
}
const esc = (s) => String(s == null ? "" : s).replace(/[&<>"]/g, (c) =>
  ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

// data d'un résultat -> [[libellé, texte], …] (réutilise les libellés et le formatage de l'app)
function dataPairs(r) {
  const out = [];
  for (const [k, v] of Object.entries(r.data || {})) {
    if (k.startsWith("_")) continue;
    if (v == null || v === "" || (Array.isArray(v) && !v.length)) continue;
    out.push([FIELD_LABEL[k] || k, fmtValue(v)]);
  }
  return out;
}

// cibles distinctes (points d'entrée) de tout le dossier
function reportTargets() {
  const seen = new Map();
  for (const it of reportEntries()) {
    const v = it.query?.value;
    if (v && !seen.has(v)) seen.set(v, it.query.type || "");
  }
  return [...seen.entries()].map(([value, type]) => ({ value, type }));
}

function openReport() {
  if (!report.items.size) return;
  let meta = {};
  try { meta = JSON.parse(localStorage.getItem("pandite-report-meta") || "{}"); } catch {}
  const targets = reportTargets();
  const main = targets.map((t) => t.value).join(", ") || state.query?.value || "";
  $("#rm-case").value = meta.case || (main ? "Investigation — " + main : "Investigation OSINT");
  $("#rm-client").value = meta.client || "";
  $("#rm-analyst").value = meta.analyst || "";
  $("#rm-class").value = meta.class || "Interne — TLP:AMBER";

  const entries = reportEntries();
  const accounts = entries.filter((e) => e.result.category === "account").length;
  const infos = entries.length - accounts;
  $("#rm-summary").value =
    `L'enquête recoupe ${targets.length} point(s) d'entrée (${targets.map((t) => (TYPE_LABEL[t.type] || t.type || "?") + " « " + t.value + " »").join(", ")}). `
    + `Le dossier rassemble ${accounts} compte(s) rattaché(s)`
    + (infos ? ` et ${infos} élément(s) d'information` : "") + ", "
    + "reliés par pivots successifs (voir cartographie).";
  $("#rm-reco").value = meta.reco || [
    "Restreindre la visibilité des informations personnelles exposées.",
    "Dissocier les pseudonymes entre plateformes pour casser la chaîne de pivoting.",
    "Sensibiliser la cible au risque d'ingénierie sociale lié à l'exposition croisée.",
  ].join("\n");

  renderReportRows();
  $("#report-dialog").showModal();
}

function renderReportRows() {
  const box = $("#report-rows");
  const entries = reportEntries();
  $("#report-rows-count").textContent = entries.length;
  if (!entries.length) {
    box.replaceChildren(el("p", "muted", "Aucun élément dans le dossier. Fermez, lancez des recherches et cochez les résultats qui concernent la personne — ils s'accumulent ici."));
    return;
  }
  // regroupe par point d'entrée (recherche) pour montrer la corrélation entre sections
  const order = { confirmed: 0, possible: 1, info: 2, notfound: 3 };
  const groups = new Map();
  for (const it of entries) {
    const g = it.query?.value || "Sans recherche associée";
    if (!groups.has(g)) groups.set(g, { type: it.query?.type, items: [] });
    groups.get(g).items.push(it);
  }
  const frag = [];
  for (const [gval, g] of groups) {
    g.items.sort((a, b) => (order[bucket(a.result)] ?? 9) - (order[bucket(b.result)] ?? 9)
      || a.result.platform.localeCompare(b.result.platform));
    frag.push(el("div", "report-group-label",
      `${TYPE_LABEL[g.type] || g.type || "Recherche"} · ${gval} (${g.items.length})`));
    for (const it of g.items) frag.push(reportRowNode(it));
  }
  box.replaceChildren(...frag);
}

function reportRowNode(it) {
  const r = it.result;
  const key = reportKey(r);
  const row = el("div", "report-row");
  row.dataset.key = key;
  const head = el("div", "report-row-head");
  head.append(el("strong", null, r.platform));
  if (r.url && safeUrl(r.url)) {
    const a = el("a", "report-row-url", r.url); a.href = safeUrl(r.url);
    a.target = "_blank"; a.rel = "noopener noreferrer";
    head.append(a);
  }
  const rm = el("button", "report-row-rm", "✕");
  rm.type = "button"; rm.title = "Retirer du dossier";
  rm.addEventListener("click", () => {
    report.items.delete(key); updateReportBtn(); saveReport(); renderReportRows(); renderCards();
  });
  head.append(rm);
  const ctrls = el("div", "report-row-ctrls");
  const sel = el("select", "report-row-level");
  const def = defaultLevel(r);
  LEVELS.forEach((lv) => { const o = el("option", null, lv); o.value = lv; if (lv === def) o.selected = true; sel.append(o); });
  const ev = el("input", "report-row-ev");
  ev.type = "text"; ev.placeholder = "Preuve du lien (ex. bio « aka xavhmr »)"; ev.value = defaultEvidence(r);
  ctrls.append(sel, ev);
  row.append(head, ctrls);
  return row;
}

function reportModel() {
  const meta = {
    case: $("#rm-case").value.trim(),
    client: $("#rm-client").value.trim(),
    analyst: $("#rm-analyst").value.trim(),
    class: $("#rm-class").value.trim(),
    summary: $("#rm-summary").value.trim(),
    reco: $("#rm-reco").value.trim(),
  };
  try { localStorage.setItem("pandite-report-meta", JSON.stringify(meta)); } catch {}
  const rows = [...$("#report-rows").querySelectorAll(".report-row")].map((row) => {
    const it = report.items.get(row.dataset.key);
    return it && {
      result: it.result,
      query: it.query,
      level: row.querySelector(".report-row-level").value,
      evidence: row.querySelector(".report-row-ev").value.trim(),
    };
  }).filter(Boolean);
  return { meta, rows };
}

function levelClass(lv) {
  if (lv.startsWith("1")) return "lv1";
  if (lv.startsWith("2")) return "lv2";
  if (lv.startsWith("3")) return "lv3";
  if (lv.startsWith("4")) return "lv4";
  return "lvx";
}

function reportHtml({ meta, rows }) {
  const now = new Date();
  const date = now.toLocaleString("fr-FR", { dateStyle: "long", timeStyle: "short" });

  // points d'entrée distincts (toutes les recherches du dossier)
  const targets = [], seenT = new Set();
  for (const { query } of rows) {
    if (query?.value && !seenT.has(query.value)) { seenT.add(query.value); targets.push(query); }
  }
  const target = targets.map((t) => t.value).join(", ") || "";

  const accounts = rows.filter((x) => x.result.category === "account");
  const others = rows.filter((x) => x.result.category !== "account");

  // périmètre : noms, pseudos, emails, téléphones, domaines repérés dans le dossier
  const pseudos = new Set(), emails = new Set(), names = new Set(), phones = new Set(), domains = new Set();
  for (const { result: r } of rows) {
    const d = r.data || {};
    if (d.username) pseudos.add(d.username);
    if (d.email) emails.add(d.email);
    const m = (r.url || "").match(/@([A-Za-z0-9_.]+)/);
    if (m) pseudos.add(m[1]);
  }
  for (const t of targets) {
    if (t.type === "username") pseudos.add(t.value);
    else if (t.type === "email") emails.add(t.value);
    else if (t.type === "name") names.add(t.value);
    else if (t.type === "phone") phones.add(t.value);
    else if (t.type === "domain" || t.type === "ip") domains.add(t.value);
  }

  const metaRows = [
    ["Cas / Enquête", meta.case], ["Commanditaire", meta.client],
    ["Analyste", meta.analyst], ["Date", date],
    ["Niveau de classification", meta.class], ["Nature des sources", "Sources ouvertes (OSINT)"],
  ].filter(([, v]) => v).map(([k, v]) => `<tr><th>${esc(k)}</th><td>${esc(v)}</td></tr>`).join("");

  const perimetre = [
    targets.length ? `<li><b>Points d'entrée</b> : ${targets.map((t) => `${esc(TYPE_LABEL[t.type] || t.type || "?")} « ${esc(t.value)} »`).join(", ")}</li>` : "",
    names.size ? `<li><b>Nom(s)</b> : ${[...names].map(esc).join(", ")}</li>` : "",
    pseudos.size ? `<li><b>Pseudonyme(s)</b> : ${[...pseudos].map(esc).join(", ")}</li>` : "",
    emails.size ? `<li><b>Adresse(s) e-mail</b> : ${[...emails].map(esc).join(", ")}</li>` : "",
    phones.size ? `<li><b>Téléphone(s)</b> : ${[...phones].map(esc).join(", ")}</li>` : "",
    domains.size ? `<li><b>Domaine(s) / IP</b> : ${[...domains].map(esc).join(", ")}</li>` : "",
  ].filter(Boolean).join("");

  const multi = targets.length > 1;
  const acctTable = accounts.length ? `
    <h2>3. Cartographie des comptes</h2>
    <table class="map">
      <thead><tr><th>Plateforme</th><th>Compte / URL</th>${multi ? "<th>Trouvé via</th>" : ""}<th>Preuve du lien</th><th>Fiabilité</th></tr></thead>
      <tbody>${accounts.map(({ result: r, query, level, evidence }) => {
        const u = r.url && safeUrl(r.url);
        const cell = u ? `<a href="${esc(u)}">${esc(r.url)}</a>` : "—";
        const via = multi ? `<td>${esc(query?.value || "—")}</td>` : "";
        return `<tr><td>${esc(r.platform)}</td><td>${cell}</td>${via}<td>${esc(evidence || "—")}</td>`
          + `<td class="${levelClass(level)}">${esc(level)}</td></tr>`;
      }).join("")}</tbody>
    </table>` : "";

  const otherBlocks = others.length ? `
    <h2>${accounts.length ? "4" : "3"}. Autres informations</h2>
    ${others.map(({ result: r, level, evidence }) => {
      const pairs = dataPairs(r);
      const u = r.url && safeUrl(r.url);
      return `<div class="info-block">
        <h3>${esc(r.platform)} <span class="badge ${levelClass(level)}">${esc(level)}</span></h3>
        ${u ? `<p class="src">Source : <a href="${esc(u)}">${esc(r.url)}</a></p>` : ""}
        ${evidence ? `<p class="ev">${esc(evidence)}</p>` : ""}
        ${pairs.length ? `<table class="kv"><tbody>${pairs.map(([k, v]) =>
          `<tr><th>${esc(k)}</th><td>${esc(v)}</td></tr>`).join("")}</tbody></table>` : ""}
      </div>`;
    }).join("")}` : "";

  const recoList = meta.reco ? `
    <h2>${(accounts.length ? 1 : 0) + (others.length ? 1 : 0) + 3}. Recommandations</h2>
    <ul>${meta.reco.split("\n").filter((l) => l.trim()).map((l) => `<li>${esc(l.trim())}</li>`).join("")}</ul>` : "";

  return `<!doctype html><html lang="fr"><head><meta charset="utf-8">
<title>Rapport OSINT — ${esc(target)}</title>
<style>
  :root { --navy:#1f3a5f; --line:#d8dee9; --ink:#1a1a1a; }
  * { box-sizing: border-box; }
  body { font: 15px/1.55 -apple-system,Segoe UI,Roboto,Arial,sans-serif; color: var(--ink); max-width: 820px; margin: 32px auto; padding: 0 24px; }
  h1 { color: var(--navy); font-size: 26px; margin: 0 0 4px; }
  .sub { color: #555; margin: 0 0 24px; font-size: 16px; }
  h2 { color: var(--navy); font-size: 19px; margin: 28px 0 10px; border-bottom: 2px solid var(--line); padding-bottom: 4px; }
  h3 { font-size: 16px; margin: 16px 0 6px; }
  table { border-collapse: collapse; width: 100%; margin: 8px 0; font-size: 14px; }
  th, td { border: 1px solid var(--line); padding: 6px 9px; text-align: left; vertical-align: top; }
  table.meta th, table.kv th { background: #f3f5f8; width: 34%; white-space: nowrap; }
  table.map thead th { background: var(--navy); color: #fff; }
  table.map tr:nth-child(even) td { background: #f7f9fb; }
  a { color: #2a5db0; word-break: break-all; }
  ul { margin: 6px 0; padding-left: 20px; }
  .info-block { margin: 12px 0; }
  .src, .ev { margin: 2px 0; font-size: 13px; color: #444; }
  .badge { font-size: 12px; padding: 1px 7px; border-radius: 10px; vertical-align: middle; }
  .lv1 { color: #0a7a2f; font-weight: 600; } .badge.lv1 { background: #d8f3e0; }
  .lv2 { color: #a46a00; } .badge.lv2 { background: #fdeccd; }
  .lv3 { color: #7a6a00; } .badge.lv3 { background: #f6f0cf; }
  .lv4 { color: #a33; } .badge.lv4 { background: #f6dede; }
  .lvx { color: #555; } .badge.lvx { background: #e9edf2; }
  footer { margin-top: 32px; padding-top: 10px; border-top: 1px solid var(--line); color: #777; font-size: 12px; }
  @media print { body { margin: 0; max-width: none; } a { color: var(--ink); } h2 { break-after: avoid; } .info-block, tr { break-inside: avoid; } }
</style></head><body>
  <h1>Rapport d'investigation OSINT</h1>
  <p class="sub">Empreinte numérique — ${targets.length > 1 ? "Points d'entrée" : "Cible"} : ${esc(target)}</p>
  <table class="meta"><tbody>${metaRows}</tbody></table>
  ${meta.summary ? `<h2>1. Résumé exécutif</h2><p>${esc(meta.summary)}</p>` : ""}
  ${perimetre ? `<h2>2. Périmètre</h2><ul>${perimetre}</ul>` : ""}
  ${acctTable}
  ${otherBlocks}
  ${recoList}
  <footer>Généré par PANDITE le ${esc(date)} · sources ouvertes · usage légal (soi-même, personnes consentantes, missions autorisées, CTF)</footer>
</body></html>`;
}

function generateReport() {
  const model = reportModel();
  if (!model.rows.length) return;
  const w = window.open("", "_blank");
  if (!w) { alert("Autorisez les fenêtres surgissantes pour afficher le rapport."); return; }
  w.document.open();
  w.document.write(reportHtml(model));
  w.document.close();
  w.focus();
  setTimeout(() => { try { w.print(); } catch {} }, 400);
}

// ---------- évènements ----------
$("#report-btn").addEventListener("click", openReport);
$("#report-close").addEventListener("click", () => $("#report-dialog").close());
$("#report-generate").addEventListener("click", generateReport);
$("#report-clear").addEventListener("click", () => {
  if (!report.items.size || confirm("Vider tout le dossier d'enquête (toutes les recherches) ?")) {
    report.items.clear(); updateReportBtn(); saveReport(); renderReportRows(); renderCards();
  }
});
$("#report-pick-confirmed").addEventListener("click", () => {
  for (const r of state.shown) if (bucket(r) === "confirmed") addToReport(r);
  updateReportBtn(); saveReport(); renderReportRows(); renderCards();
});
$("#search-form").addEventListener("submit", search);
$("#cancel-btn").addEventListener("click", cancelSearch);
$("#new-analysis").addEventListener("click", newAnalysis);
$("#attach").addEventListener("click", () => $("#img-file").click());
$("#img-file").addEventListener("change", (e) => pickImage(e.target.files[0]));
// glisser-déposer ou coller une image : bascule automatiquement sur le type « Image »
const toImage = () => { if (state.forcedType !== "image") document.querySelector('.type[data-type="image"]').click(); };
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
  const isImage = type === "image";
  $("#attach").hidden = !isImage;
  document.querySelector("label.advanced").hidden = isImage;
  $("#q").placeholder = isImage ? "Adresse d'une image (https://…), ou 📎 Fichier / glisser-déposer / Ctrl+V"
    : "jane.doe@gmail.com, janedoe, +33 6 12 34 56 78, 8.8.8.8, Jane Doe";
  if (!isImage) state.imgFile = null;
  refreshDetected();
  $("#q").focus();
}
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
$("#filter").addEventListener("input", (e) => { state.text = e.target.value; renderCards(); });
$("#export").addEventListener("click", exportJson);
$("#show-possible").addEventListener("change", (e) => { state.showPossible = e.target.checked; renderGraph(); });
$("#rerun").addEventListener("click", () => search());

// mode avancé : `wmn_all` (désactivé par défaut) remplace `wmn` ; null = modules actifs par défaut
let allModules = [];
function selectedModules() {
  if (!$("#advanced").checked || !allModules.length) return null;
  return allModules.filter((m) => (m.enabled || m.name === "wmn_all"))
    .map((m) => m.name).filter((n) => n !== "wmn");
}

const INPUT_LABEL = { email: "Email", username: "Pseudo", phone: "Téléphone", ip: "IP", domain: "Domaine", name: "Nom", image: "Image" };
function showModules() {
  const order = ["email", "username", "phone", "domain", "ip", "name", "image"];
  const groups = order.map((t) => {
    const mods = allModules.filter((m) => m.inputs.includes(t));
    if (!mods.length) return document.createTextNode("");
    const sec = el("section", "mod-group");
    sec.append(el("h3", null, `${INPUT_LABEL[t]} (${mods.filter((m) => m.enabled).length} actifs)`));
    const ul = el("ul");
    mods.forEach((m) => {
      const li = el("li", m.enabled ? "" : "off");
      li.append(el("b", null, m.name), el("span", null, ` — ${m.description || ""}`));
      if (!m.enabled) li.append(el("span", "tag", " désactivé (mode avancé)"));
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

// cartes de type sur l'accueil : un clic force le type (comme les pastilles)
const TYPE_CARDS = [
  { type: "email", label: "Email" }, { type: "username", label: "Pseudo" },
  { type: "phone", label: "Téléphone" }, { type: "domain", label: "Domaine / IP" },
  { type: "name", label: "Nom" }, { type: "image", label: "Image" },
];
function buildTypeCards(mods) {
  const box = $("#type-cards");
  if (!box) return;
  box.replaceChildren(...TYPE_CARDS.map(({ type, label }) => {
    const types = type === "domain" ? ["domain", "ip"] : [type];
    const n = mods.filter((m) => m.enabled && m.inputs.some((i) => types.includes(i))).length;
    const b = el("button", "type-card");
    b.type = "button";
    b.append(el("div", "tc-name", label),
      el("div", "tc-count", n ? `${n} module${n > 1 ? "s" : ""}` : "liens"));
    b.addEventListener("click", () => { selectType(type); window.scrollTo({ top: 0 }); });
    return b;
  }));
}

fetch("/api/modules").then((r) => r.json()).then((mods) => {
  allModules = mods;
  updateModuleCount();
  buildTypeCards(mods);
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
    markTermsAccepted();
    $("#terms-dialog").close();
    $("#error").hidden = true;
    $("#q").focus();
  } catch {
    $("#terms-accept").disabled = false;
  }
});
fetch("/api/terms").then((r) => r.json()).then((t) => {
  if (t.history_days) $("#terms-days").textContent = t.history_days;
  if (t.accepted) markTermsAccepted();
  else showTerms();
}).catch(() => {});

// historique des recherches
$("#history-btn").addEventListener("click", () => { renderHistory(); $("#history-dialog").showModal(); });
$("#history-close").addEventListener("click", () => $("#history-dialog").close());

// lien direct : /?q=...&type=email
const params = new URLSearchParams(location.search);
// restaure la dernière recherche au rafraîchissement (sauf si un lien direct ?q= lance une recherche)
loadHistory(!params.get("q"));
if (!state.history.length || params.get("q")) $("#q").focus();
if (params.get("q")) {
  $("#q").value = params.get("q");
  const t = params.get("type");
  if (t) document.querySelector(`.type[data-type="${CSS.escape(t)}"]`)?.click();
  refreshDetected();
  $("#search-form").requestSubmit();
}

// ---------- bandeau « connecter Google » (1re visite, tant que non connecté et non refusé) ----------
(async () => {
  let seen = null;
  try { seen = localStorage.getItem("google-banner"); } catch {}
  if (seen) return;
  await termsAccepted; // une chose à la fois : d'abord l'accord, ensuite la proposition Google
  try {
    const acc = await (await fetch("/api/account")).json();
    if (acc.google) $("#accounts-link").textContent = "Mes comptes ✓";
    else if (acc.ghunt_available) $("#google-banner").hidden = false;
  } catch {}
})();
$("#banner-later").addEventListener("click", () => {
  $("#google-banner").hidden = true;
  try { localStorage.setItem("google-banner", "later"); } catch {}
});

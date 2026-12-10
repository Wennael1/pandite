"use strict";
// Écran Historique (/historique) : une seule liste, celle du serveur (GET /api/history), avec pour chaque
// recherche Rouvrir (résultats gardés dans ce navigateur, voir search.js), Relancer et Supprimer ;
// plus la comparaison de deux recherches (GET /api/history/compare).

const HISTORY_LIMIT = 500;
const history_ = { rows: [], snapshots: [] };
const fmtDate = (ts) => new Date(ts * 1000).toLocaleString("fr-FR", { dateStyle: "short", timeStyle: "short" });
const LEVEL_COUNTS = [["confirmé", "confirmed"], ["probable", "probable"], ["possible", "possible"]];

for (const [value, label] of Object.entries(TYPE_LABEL)) {
  const o = el("option", null, label);
  o.value = value;
  $("#history-type").append(o);
}

async function loadServerHistory() {
  const status = $("#history-status");
  try {
    const [r] = await Promise.all([fetch(`/api/history?limit=${HISTORY_LIMIT}`), termsInfo]);
    if (!r.ok) throw new Error(`erreur ${r.status}`);
    history_.rows = await r.json();
  } catch (e) {
    status.textContent = `Historique indisponible : ${e.message === "Failed to fetch" ? "serveur injoignable" : e.message}.`;
    status.hidden = false;
    return;
  }
  status.hidden = true;
  pruneSnapshots();
  renderHistoryTable();
  fillCompare();
}

// retire de ce navigateur les résultats de recherches que le serveur n'a plus (supprimées, expirées)
function pruneSnapshots() {
  const { list, active } = readSnapshots();
  const ids = new Set(history_.rows.map((h) => h.id));
  const kept = history_.rows.length < HISTORY_LIMIT ? list.filter((h) => !h.historyId || ids.has(h.historyId)) : list;
  if (kept.length !== list.length) {
    state.history = kept;
    state.activeId = kept.some((h) => h.id === active) ? active : "";
    saveHistory();
  }
  history_.snapshots = kept;
}

function matchesFilter(h) {
  const text = $("#history-filter").value.trim().toLowerCase();
  const type = $("#history-type").value;
  return (!type || h.type === type) && (!text || `${h.query} ${h.keyword || ""}`.toLowerCase().includes(text));
}

function renderHistoryTable() {
  const rows = history_.rows.filter(matchesFilter);
  $("#history-count").textContent = history_.rows.length;
  const empty = !rows.length;
  $("#history-table").hidden = empty;
  $("#history-empty").hidden = !empty;
  if (empty) {
    const none = !history_.rows.length;
    $("#history-empty-text").textContent = none
      ? "Aucune recherche pour l'instant. Les recherches lancées depuis l'écran Enquête apparaîtront ici."
      : "Aucune recherche ne correspond au filtre.";
    $("#history-empty-go").hidden = !none;
  }
  $("#history-rows").replaceChildren(...rows.map(historyRow));
}

function cell(label, content, cls) {
  const td = el("td", cls || null);
  td.dataset.label = label;
  if (content instanceof Node) td.append(content); else td.textContent = content ?? "";
  return td;
}

function historyRow(h) {
  const tr = el("tr");
  const snap = snapshotFor(h, history_.snapshots);
  const time = el("time", null, fmtDate(h.started_at));
  time.dateTime = new Date(h.started_at * 1000).toISOString();
  const target = el("span", "mono target", h.query + (h.keyword ? ` · ${h.keyword}` : ""));
  tr.append(cell("Date", time), cell("Cible", target), cell("Type", TYPE_LABEL[h.type] || h.type));
  // compteurs : ceux de l'écran Enquête (doublons fusionnés) si la recherche est gardée ici, sinon ceux du
  // serveur (un par résultat, avant fusion des doublons entre modules)
  for (const [key, cls] of LEVEL_COUNTS) {
    const n = snap?.counts ? snap.counts[cls] || 0 : h.summary?.[key] || 0;
    const td = cell({ confirmed: "Confirmés", probable: "Probables", possible: "Possibles" }[cls], String(n), "num");
    td.title = snap?.counts ? "Comme sur l'écran Enquête (doublons fusionnés)" : "Comptés par le serveur, avant fusion des doublons";
    if (n) td.classList.add(`count-${cls}`);
    tr.append(td);
  }
  tr.append(cell("Durée", fmtSec(h.duration || 0), "num"));
  tr.append(cell("État", h.cancelled ? el("span", "badge warn", "Annulée") : el("span", "badge", "Terminée")));

  const actions = el("div", "row-actions");
  const reopen = el("button", "btn small", "Rouvrir");
  reopen.type = "button";
  reopen.setAttribute("aria-label", `Rouvrir la recherche ${h.query} du ${fmtDate(h.started_at)}`);
  if (snap) {
    reopen.addEventListener("click", () => {
      try { localStorage.setItem("pandite-active", snap.id); } catch {}
      location.href = "/";
    });
  } else {
    reopen.disabled = true;
  }
  const rerun = el("a", "btn small", "Relancer");
  rerun.href = `/#relance=${h.id}`;
  rerun.setAttribute("aria-label", `Relancer la recherche ${h.query}`);
  const rm = el("button", "btn small danger", "Supprimer");
  rm.type = "button";
  rm.setAttribute("aria-label", `Supprimer la recherche ${h.query} du ${fmtDate(h.started_at)}`);
  rm.addEventListener("click", () => deleteSearch(h, snap, tr));
  actions.append(reopen, rerun, rm);
  const actionCell = cell("Actions", actions, "actions");
  if (!snap) actionCell.append(el("small", "muted", "Copie locale indisponible. Utilisez « Relancer »."));
  tr.append(actionCell);
  return tr;
}

async function deleteSearch(h, snap, tr) {
  if (!confirm(`Supprimer la recherche « ${h.query} » du ${fmtDate(h.started_at)} et son journal d'audit ?`)) return;
  try {
    const r = await fetch(`/api/history/${h.id}`, { method: "DELETE" });
    if (!r.ok && r.status !== 404) throw new Error(`erreur ${r.status}`);
  } catch (e) {
    $("#history-status").textContent = `Suppression impossible : ${e.message}.`;
    $("#history-status").hidden = false;
    return;
  }
  // focus : sur la ligne qui prend sa place (ou le filtre) pour ne pas perdre sa place au clavier
  const index = [...tr.parentNode.children].indexOf(tr);
  history_.rows = history_.rows.filter((x) => x.id !== h.id);
  if (snap) {
    const { list, active } = readSnapshots();
    state.history = list.filter((x) => x.id !== snap.id);
    state.activeId = active === snap.id ? "" : active;
    saveHistory();
    history_.snapshots = state.history;
  }
  renderHistoryTable();
  fillCompare();
  $("#history-status").textContent = `Recherche « ${h.query} » supprimée.`;
  $("#history-status").hidden = false;
  const rows = $("#history-rows").children;
  const row = rows[Math.min(index, rows.length - 1)];
  (row?.querySelector(".danger") || $("#history-filter")).focus();
}

// ---------- comparaison de deux recherches (historique du serveur) ----------
const COMPARE_GROUPS = [
  ["renamed", "Renommages (même identifiant stable)"], ["reassigned", "Réattributions (même pseudo, identifiant différent)"],
  ["appeared", "Apparus"], ["disappeared", "Disparus (absence constatée)"], ["changed", "Changés"],
  ["unreachable", "Pannes ou accès bloqués (rien n’est conclu)"], ["not_rerun", "Non relancés"],
];
function fillCompare() {
  const rows = history_.rows;
  const label = (h) => `${TYPE_LABEL[h.type] || h.type} · ${h.query} · ${fmtDate(h.started_at)}${h.cancelled ? " (annulée)" : ""}`;
  const latest = new Map();
  let pair;
  for (const row of rows) {
    const key = `${row.type}:${row.query.toLowerCase()}`;
    if (latest.has(key)) {
      pair = [row, latest.get(key)];
      break;
    }
    latest.set(key, row);
  }
  const [older, recent] = pair || [rows[1], rows[0]];
  for (const [id, pick] of [["#compare-old", older], ["#compare-new", recent]]) {
    const sel = $(id);
    const keep = sel.value;
    sel.replaceChildren(...rows.map((h) => { const o = el("option", null, label(h)); o.value = h.id; return o; }));
    if (keep && rows.some((h) => String(h.id) === keep)) sel.value = keep;
    else if (pick) sel.value = pick.id;
  }
  $("#compare-go").disabled = rows.length < 2;
  if (rows.length < 2) $("#compare-out").replaceChildren(el("p", "muted", "Il faut au moins deux recherches dans l'historique."));
}
async function runCompare() {
  const out = $("#compare-out");
  const p = new URLSearchParams({ old: $("#compare-old").value, new: $("#compare-new").value });
  if (p.get("old") === p.get("new")) {
    out.replaceChildren(el("p", "error", "Choisissez deux recherches distinctes."));
    return;
  }
  out.replaceChildren(el("p", "muted", "Comparaison…"));
  let d;
  try {
    await termsAccepted;
    const r = await fetch(`/api/history/compare?${p}`);
    d = await r.json();
    if (!r.ok) throw new Error(typeof d.detail === "string" ? d.detail : `erreur ${r.status}`);
  } catch (e) { out.replaceChildren(el("p", "error", `Comparaison impossible : ${e.message}`)); return; }
  const parts = [el("p", "muted", `${d.unchanged} inchangé(s).`)];
  if (d.scope_changed) parts.unshift(el("p", "muted", "Le mot-clé, le mode ou la sélection de sources diffère entre ces recherches."));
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

$("#history-filter").addEventListener("input", renderHistoryTable);
$("#history-type").addEventListener("change", renderHistoryTable);
$("#compare-go").addEventListener("click", runCompare);
termsInfo.then((t) => { if (t.history_days) $("#history-days").textContent = t.history_days; });
loadServerHistory();

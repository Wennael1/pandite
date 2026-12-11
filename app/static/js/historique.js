"use strict";
const PAGE_SIZE = 25;
const history_ = { rows: [], comparison: [], offset: 0, more: false };
const fmtDate = (ts) => new Date(ts * 1000).toLocaleString("fr-FR", { dateStyle: "short", timeStyle: "short" });
const LEVEL_COUNTS = [["confirmé", "confirmed"], ["probable", "probable"], ["possible", "possible"]];

for (const [value, label] of Object.entries(TYPE_LABEL)) {
  const o = el("option", null, label);
  o.value = value;
  $("#history-type").append(o);
}

async function loadServerHistory(offset = 0) {
  const status = $("#history-status");
  status.textContent = "Chargement…";
  status.hidden = false;
  $("#history-prev").disabled = $("#history-next").disabled = true;
  try {
    const [r] = await Promise.all([fetch(`/api/history?limit=${PAGE_SIZE + 1}&offset=${offset}`), termsInfo]);
    if (!r.ok) throw new Error(`erreur ${r.status}`);
    const rows = await r.json();
    if (!rows.length && offset) return loadServerHistory(Math.max(0, offset - PAGE_SIZE));
    history_.rows = rows.slice(0, PAGE_SIZE);
    history_.more = rows.length > PAGE_SIZE;
    history_.offset = offset;
    status.hidden = true;
    renderHistoryTable();
    $("#history-prev").disabled = !offset;
    $("#history-next").disabled = !history_.more;
    $("#history-page").textContent = `Page ${Math.floor(offset / PAGE_SIZE) + 1}`;
    return true;
  } catch (e) {
    status.textContent = `Historique indisponible. ${e.message === "Failed to fetch" ? "Serveur injoignable" : e.message}.`;
    $("#history-prev").disabled = !history_.offset;
    $("#history-next").disabled = !history_.more;
    return false;
  }
}
async function loadComparison() {
  try {
    const response = await fetch("/api/history?limit=500");
    if (!response.ok) throw new Error();
    history_.comparison = await response.json();
    fillCompare();
  } catch {
    $("#compare-out").textContent = "Impossible de charger les recherches à comparer.";
  }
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
  const time = el("time", null, fmtDate(h.started_at));
  time.dateTime = new Date(h.started_at * 1000).toISOString();
  const target = el("span", "mono target", h.query + (h.keyword ? ` · ${h.keyword}` : ""));
  tr.append(cell("Date", time), cell("Cible", target), cell("Type", TYPE_LABEL[h.type] || h.type));
  for (const [key, cls] of LEVEL_COUNTS) {
    const n = h.summary?.[key] || 0;
    const td = cell({ confirmed: "Confirmés", probable: "Probables", possible: "Possibles" }[cls], String(n), "num");
    td.title = "Comptés par le serveur, avant fusion des doublons";
    if (n) td.classList.add(`count-${cls}`);
    tr.append(td);
  }
  tr.append(cell("Durée", fmtSec(h.duration || 0), "num"));
  tr.append(cell("État", h.cancelled ? el("span", "badge warn", "Annulée") : el("span", "badge", "Terminée")));

  const actions = el("div", "row-actions");
  const reopen = h.has_results ? el("a", "btn small", "Rouvrir") : el("button", "btn small", "Rouvrir");
  reopen.setAttribute("aria-label", `Rouvrir la recherche ${h.query} du ${fmtDate(h.started_at)}`);
  if (h.has_results) reopen.href = `/#ouvrir=${h.id}`;
  else { reopen.type = "button"; reopen.disabled = true; }
  const rerun = el("a", "btn small", "Relancer");
  rerun.href = `/#relance=${h.id}`;
  rerun.setAttribute("aria-label", `Relancer la recherche ${h.query}`);
  const rm = el("button", "btn small danger", "Supprimer");
  rm.type = "button";
  rm.setAttribute("aria-label", `Supprimer la recherche ${h.query} du ${fmtDate(h.started_at)}`);
  rm.addEventListener("click", () => deleteSearch(h, tr));
  actions.append(reopen, rerun, rm);
  const actionCell = cell("Actions", actions, "actions");
  if (!h.has_results) actionCell.append(el("small", "muted", "Résultats complets indisponibles."));
  tr.append(actionCell);
  return tr;
}

async function deleteSearch(h, tr) {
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
  if (activeSearchId() === String(h.id)) {
    try { sessionStorage.removeItem("pandite-active"); } catch {}
  }
  await Promise.all([loadServerHistory(history_.offset), loadComparison()]);
  window.dispatchEvent(new Event("pandite:dossier"));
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
  const rows = history_.comparison;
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
$("#history-prev").addEventListener("click", async () => {
  await loadServerHistory(Math.max(0, history_.offset - PAGE_SIZE));
  ($("#history-prev").disabled ? $("#history-next") : $("#history-prev")).focus();
});
$("#history-next").addEventListener("click", async () => {
  await loadServerHistory(history_.offset + PAGE_SIZE);
  ($("#history-next").disabled ? $("#history-prev") : $("#history-next")).focus();
});
loadServerHistory();
loadComparison();

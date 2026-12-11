"use strict";
// Preuve et dossier : relecture des résultats (validé / faux positif, motif, note), notes du dossier.
// Tout est gardé sur le serveur, par session (app/evidence_routes.py), et effacé avec « Effacer mes données ».

// ---------- relecture d'un résultat ----------
let reviewing = null;
function openReview(r) {
  reviewing = r;
  const rv = reviewOf(r) || {};
  $("#review-target").textContent = [r.platform, r.url].filter(Boolean).join(" · ");
  for (const x of document.querySelectorAll('input[name="review-verdict"]')) x.checked = x.value === (rv.verdict || "");
  $("#review-reason").value = rv.reason || "";
  $("#review-note").value = rv.note || "";
  $("#review-error").hidden = true;
  $("#review-dialog").showModal();
}

async function saveReview() {
  const r = reviewing, key = r && resultKey(r);
  if (!key) return;
  const verdict = document.querySelector('input[name="review-verdict"]:checked')?.value || null;
  const body = { key, verdict, reason: $("#review-reason").value.trim(), note: $("#review-note").value.trim() };
  const err = $("#review-error");
  if (verdict && !body.reason) {
    err.textContent = "Indiquez le motif de la décision : ce qui la fonde.";
    err.hidden = false;
    $("#review-reason").focus();
    return;
  }
  try {
    if (!report.id) throw new Error("Choisissez un dossier actif dans Rapport.");
    await dossierWrite;
    const d = await dossierRequest(dossierPath(), "PATCH", { review: body, review_history_id: state.historyId });
    if (d.reviews?.[key]) reviews.set(key, d.reviews[key]); else reviews.delete(key);
  } catch (e) {
    err.textContent = `Relecture non enregistrée : ${e.message}`;
    err.hidden = false;
    return;
  }
  $("#review-dialog").close();
  render();
}

// ---------- capture de preuve à la demande ----------
const captures = new Map(); // clé stable du résultat -> [capture]
let captureAvailable = null; // null : inconnu, false : Chromium absent du serveur
const capturesOf = (r) => (resultKey(r) && captures.get(resultKey(r))) || [];
async function loadCaptures() {
  try {
    captures.clear();
    if (!report.id) { renderImportedCaptures(); return; }
    const r = await fetch(`/api/captures?dossier_id=${report.id}`);
    if (!r.ok) return;
    const d = await r.json();
    captureAvailable = d.available;
    for (const c of d.items) (captures.get(c.result_key) || captures.set(c.result_key, []).get(c.result_key)).push(c);
  } catch {}
  renderImportedCaptures();
}
const fmtUtc = (iso) => String(iso || "").replace("T", " ").replace(/\.\d+Z$/, " UTC").replace(/Z$/, " UTC");
// bloc « Preuves capturées » et bouton « Capturer » d'une carte
function fillCaptures(node, r) {
  const btn = node.querySelector(".capture-btn");
  btn.hidden = !(r.exists && r.url && safeUrl(r.url) && !isLink(r) && resultKey(r)) || captureAvailable === false;
  btn.onclick = () => captureResult(node._result, btn);
  const box = node.querySelector(".captures");
  const list = capturesOf(r);
  box.hidden = !list.length;
  box.replaceChildren(...list.map((c) => {
    const line = el("div", "capture-line");
    line.append(el("span", null, `Capturé le ${fmtUtc(c.captured_at)} · SHA-256 ${c.png_sha256.slice(0, 12)}… `));
    const png = el("a", "link", "PNG"); png.href = `/api/captures/${c.id}/png`; png.target = "_blank"; png.rel = "noopener";
    const html = el("a", "link", "HTML"); html.href = `/api/captures/${c.id}/html`;
    line.append(png, " · ", html);
    line.title = `URL finale : ${c.final_url} (HTTP ${c.status ?? "?"})\nSHA-256 PNG : ${c.png_sha256}\nSHA-256 HTML : ${c.html_sha256}`;
    return line;
  }));
}
function renderImportedCaptures() {
  const box = $("#dossier-imported-captures");
  if (!box || !document.getElementById?.("dossier-imported-captures")) return;
  const imported = [...captures.values()].flat().filter((capture) => capture.imported);
  const links = imported.map((capture) => {
    const row = el("li", null, [capture.title || "Capture importée", fmtUtc(capture.captured_at)].filter(Boolean).join(" · "));
    for (const kind of ["png", "html"]) {
      const link = el("a", null, kind.toUpperCase());
      link.href = `/api/captures/${capture.id}/${kind}`;
      row.append(" ", link);
    }
    return row;
  });
  const list = el("ul");
  list.append(...links);
  box.replaceChildren(links.length ? list : el("p", "muted", "Aucune capture importée."));
}
async function captureResult(r, btn) {
  const label = btn.textContent;
  btn.disabled = true; btn.textContent = "Capture…";
  try {
    if (!report.id) throw new Error("Choisissez un dossier actif dans Rapport.");
    const res = await fetch("/api/captures", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url: r.url, result_key: resultKey(r), dossier_id: report.id, history_id: state.historyId }),
    });
    const d = await res.json().catch(() => ({}));
    if (res.status === 503) captureAvailable = false;
    if (!res.ok) throw new Error(typeof d.detail === "string" ? d.detail : `erreur ${res.status}`);
    (captures.get(d.result_key) || captures.set(d.result_key, []).get(d.result_key)).push(d);
  } catch (e) {
    fail(`Capture de ${r.platform} impossible : ${e.message}`);
  } finally {
    btn.disabled = false; btn.textContent = label;
  }
  render();
}

// ---------- dossier : notes (et fiche de cadrage) ----------
const dossier = { notes: "", framing: {}, meta: {}, framing_versions: [], deliveries: [], journals: [] };
let dossierWrite = Promise.resolve(true);

function dossierPath(id = report.id) {
  return `/api/dossiers/${id}`;
}
async function dossierRequest(url, method = "GET", data, keepalive = false) {
  const headers = data instanceof Blob ? { "Content-Type": "application/octet-stream" }
    : data === undefined ? undefined : { "Content-Type": "application/json" };
  const response = await fetch(url, { method, headers, keepalive,
    body: data instanceof Blob || data === undefined ? data : JSON.stringify(data) });
  if (response.status === 204) return null;
  const value = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(typeof value.detail === "string" ? value.detail : value.detail?.[0]?.msg || `erreur ${response.status}`);
  return value;
}
function applyDossier(data = {}) {
  report.id = data.id || null;
  report.archived = Boolean(data.archived);
  report.items = new Map(data.items || []);
  Object.assign(dossier, { notes: "", notes_updated_at: null, history_ids: [], framing: {}, meta: {},
    framing_versions: [], deliveries: [], journals: [] }, data);
  reviews.clear();
  for (const [key, review] of Object.entries(data.reviews || {})) reviews.set(key, review);
  renderDossierHistory();
  updateReportBtn();
  window.dispatchEvent(new Event("pandite:dossier"));
}
function dossierMessage(text) {
  const note = $("#dossier-status") || $("#report-note");
  if (note) {
    note.textContent = text;
    note.hidden = false;
  } else fail(text);
}
async function initializeDossier() {
  const legacy = {};
  try {
    legacy.items = localStorage.getItem("pandite-report-items");
    legacy.meta = localStorage.getItem("pandite-report-meta");
  } catch {}
  const migrated = await dossierRequest("/api/dossiers/migration", "POST", legacy);
  if (migrated.migrated) {
    try {
      localStorage.removeItem("pandite-report-items");
      localStorage.removeItem("pandite-report-meta");
      localStorage.removeItem("pandite-history");
      localStorage.removeItem("pandite-active");
    } catch {}
  }
  applyDossier(migrated.active_id ? await dossierRequest(dossierPath(migrated.active_id)) : undefined);
  dossier.migrated = Boolean(migrated.migrated);
  await loadCaptures();
}
async function loadDossier() {
  if (!report.id) return;
  const data = await dossierRequest(dossierPath());
  dossier.deliveries = data.deliveries || [];
  dossier.framing_versions = data.framing_versions || [];
  renderDossierHistory();
}
function saveDossier(changes) {
  const id = report.id;
  const data = JSON.stringify(changes);
  dossierWrite = dossierWrite.then(async () => {
    try {
      if (!id || report.archived) throw new Error("Choisissez un dossier actif dans Rapport.");
      const r = await fetch(dossierPath(id), { method: "PATCH", headers: { "Content-Type": "application/json" },
        body: data, keepalive: new Blob([data]).size < 60000 });
      const value = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(typeof value.detail === "string" ? value.detail : value.detail?.[0]?.msg || `erreur ${r.status}`);
      if (id === report.id) {
        const historyChanged = JSON.stringify(dossier.history_ids) !== JSON.stringify(value.history_ids);
        dossier.framing_versions = value.framing_versions || [];
        for (const key of ["notes", "notes_updated_at", "meta", "framing", "history_ids"]) {
          if (Object.hasOwn(value, key)) dossier[key] = value[key];
        }
        renderDossierHistory();
        if (historyChanged) window.dispatchEvent(new Event("pandite:dossier-history"));
        if (Object.hasOwn(changes, "notes")) window.dispatchEvent(new Event("pandite:notes"));
      }
      return true;
    } catch (e) {
      dossierMessage(`Dossier non enregistré. ${e.message}`);
      return false;
    }
  });
  return dossierWrite;
}
async function resetDossier() {
  await dossierWrite;
  if (!report.id) throw new Error("Aucun dossier actif.");
  await dossierRequest(dossierPath() + "/content", "DELETE");
  captures.clear();
  applyDossier({ id: report.id });
}

// ---------- fiche de cadrage (écran Rapport) ----------
const FRAMING_FIELDS = { mandate: "#fr-mandate", objective: "#fr-objective", scope: "#fr-scope",
  legal_basis: "#fr-legal", consent: "#fr-consent",
  recipient: "#fr-recipient", end_date: "#fr-end" };
function fillFraming() {
  for (const [k, id] of Object.entries(FRAMING_FIELDS)) $(id).value = dossier.framing?.[k] || "";
  showFramingExpiry();
  renderDossierHistory();
}
function renderDossierHistory() {
  const versions = $("#framing-versions"), deliveries = $("#report-deliveries");
  if (!versions || !deliveries) return;
  const list = el("ol");
  for (const version of [...(dossier.framing_versions || [])].reverse()) {
    const row = el("li");
    const details = el("details");
    const fields = el("dl");
    for (const [label, value] of framingRows(version.framing)) {
      fields.append(el("dt", null, label), el("dd", null, value));
    }
    details.append(el("summary", null, fmtUtc(version.at)), fields.children.length ? fields : el("p", null, "Fiche vide"));
    row.append(details);
    list.append(row);
  }
  versions.replaceChildren(list.children.length ? list : el("p", "muted", "Aucune version enregistrée."));
  const journal = el("ul");
  for (const delivery of [...(dossier.deliveries || [])].reverse()) {
    const row = el("li", null, [fmtUtc(delivery.at), delivery.recipient, delivery.redacted ? "Expurgée" : "Complète",
      `SHA-256 ${delivery.sha256}`].filter(Boolean).join(" · "));
    if (delivery.items_to_review?.length) {
      row.append(" ", el("span", "badge warn", "À revoir"), el("p", null, delivery.items_to_review.join(", ")));
    }
    journal.append(row);
  }
  deliveries.replaceChildren(journal.children.length ? journal : el("p", "muted", "Aucune remise enregistrée."));
  const imported = $("#dossier-imported-journals");
  if (imported) imported.replaceChildren(...(dossier.journals?.length
    ? dossier.journals.map((entry) => {
      const details = el("details");
      details.append(el("summary", null, entry.target?.value || "Recherche importée"),
        el("pre", null, JSON.stringify(entry.journal, null, 2)));
      return details;
    }) : [el("p", "muted", "Aucun journal importé.")]));
}
function showFramingExpiry() {
  const end = $("#fr-end").value;
  $("#framing-expired").hidden = !(end && end < new Date().toISOString().slice(0, 10));
}
function framingChanged(framing) {
  const values = (source) => Object.keys(FRAMING_FIELDS).map((key) => source?.[key] || null);
  return JSON.stringify(values(framing)) !== JSON.stringify(values(dossier.framing));
}
// Lit la fiche et enregistre ses différences lorsqu’elle est éditée seule.
function readFraming(persist = true) {
  const framing = {};
  for (const [k, id] of Object.entries(FRAMING_FIELDS)) framing[k] = $(id).value.trim();
  framing.end_date = framing.end_date || null;
  if (persist && framingChanged(framing)) saveDossier({ framing });
  return framing;
}
const LEGAL_LABELS = [["mandate", "Mandat"], ["objective", "Finalité"], ["scope", "Périmètre"],
  ["legal_basis", "Base légale"], ["consent", "Consentement"],
  ["recipient", "Destinataire"], ["end_date", "Fin de conservation du dossier"]];
// lignes « Périmètre et méthode » tirées de la fiche de cadrage
function framingRows(framing) {
  return LEGAL_LABELS.filter(([k]) => framing?.[k]).map(([k, label]) => [label,
    k === "end_date" ? new Date(framing[k] + "T00:00:00").toLocaleDateString("fr-FR", { dateStyle: "long" }) : framing[k]]);
}

// ---------- journal d'audit joint au rapport ----------
// journaux des recherches d'où viennent les lignes du dossier (GET /api/history/{id}/journal)
async function attachJournals(model) {
  const ids = [...new Set(model.rows.map((x) => x.history_id).filter(Boolean))];
  const journals = (await Promise.all(ids.map(async (id) => {
    try {
      const r = await fetch(`/api/history/${encodeURIComponent(id)}/journal`);
      if (!r.ok) return null;
      const j = await r.json();
      return { id: j.id, target: { type: j.type, value: j.query }, started_at: j.started_at, duration: j.duration,
        journal: j.journal };
    } catch { return null; }
  }))).filter(Boolean);
  journals.push(...(dossier.journals || []));
  model.journals = $("#report-redacted").checked
    ? redactExport({ journals, entries: reportEntries() }).journals : journals;
  return model;
}
const JOURNAL_STATUS = { ok: "ok", partial: "partiel", failed: "échec", timeout: "délai dépassé", error: "erreur",
  cancelled: "annulé", not_applicable: "non applicable" };
const JOURNAL_REQUESTS_SHOWN = 4;
// annexe : une table par recherche, quelques requêtes par module (le journal complet est dans le paquet ZIP)
function journalBlocks(journals) {
  const blocks = [{ p: "Pour chaque module : version (empreinte du code et des bibliothèques), heure UTC, durée, statut, et les requêtes envoyées (URL exacte demandée, URL finale après redirections, statut HTTP). Les paramètres sensibles (jetons, clés) sont retirés des URL." }];
  for (const j of journals || []) {
    blocks.push({ h3: `${TYPE_LABEL[j.target?.type] || "Recherche"} « ${j.target?.value} » — ${new Date(j.started_at * 1000).toISOString().replace(/\.\d+Z$/, "Z")}` });
    blocks.push({ table: {
      head: ["Module", "Version", "Début (UTC)", "Durée", "Statut", "Requêtes"],
      rows: (j.journal || []).map((e) => {
        const reqs = (e.requests || []).filter((q) => !q.redirect).slice(0, JOURNAL_REQUESTS_SHOWN).flatMap((q, i) => [
          i ? { br: true } : "", { t: `${q.method || "GET"} ${q.url}`, mono: true, small: true },
          q.final_url ? [" → ", { t: q.final_url, mono: true, small: true }] : "",
          ` (${q.final_status || q.status || q.error || "?"})`]);
        const more = (e.requests_total || 0) - Math.min(JOURNAL_REQUESTS_SHOWN, (e.requests || []).filter((q) => !q.redirect).length);
        return [{ t: e.module, mono: true }, { t: e.version, small: true }, { t: e.started_at, mono: true },
          fmtSec(e.duration || 0), JOURNAL_STATUS[e.status] || e.status,
          [`${e.requests_total || 0} requête(s)${e.cache_hits ? `, ${e.cache_hits} relue(s) en cache` : ""}`,
            reqs.length ? { br: true } : "", ...reqs, more > 0 ? [{ br: true }, `… ${more} autre(s)`] : ""]];
      }),
    } });
  }
  return blocks;
}

// ---------- exports CSV et Obsidian (mis en forme par le serveur, rien n'est collecté) ----------
// par défaut : la recherche affichée (écran Enquête) ; l'écran Rapport passe les résultats du dossier
async function exportServer(kind, { query = state.query, results = state.results,
  redacted = $("#export-redacted").checked, btn = $(kind === "csv" ? "#export-csv" : "#export-obsidian") } = {}) {
  const payload = { query, results, reviews: reviewsFor(results), notes: dossier.notes || "" };
  const body = { ...(redacted ? redactExport(payload) : payload), redacted };
  btn.disabled = true;
  try {
    const r = await fetch(`/api/export/${kind}`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
    });
    if (!r.ok) throw new Error(`erreur ${r.status}`);
    const name = /filename="([^"]+)"/.exec(r.headers.get("Content-Disposition") || "")?.[1] || `osint.${kind === "csv" ? "csv" : "zip"}`;
    saveBlob(await r.blob(), name);
  } catch (e) {
    fail(`Export ${kind === "csv" ? "CSV" : "Obsidian"} impossible : ${e.message}`);
  } finally {
    btn.disabled = false;
  }
}

// ---------- paquet de remise (ZIP vérifiable hors ligne) ----------
async function downloadBundle() {
  const model = reportModel();
  if (!model.rows.length) return;
  const redacted = $("#report-redacted").checked;
  const btn = $("#report-bundle"), note = $("#report-note");
  const label = btn.textContent;
  btn.disabled = true; btn.textContent = "Préparation du paquet…"; note.hidden = true;
  try {
    if (!await dossierWrite) throw new Error("La dernière modification du dossier n’a pas été enregistrée.");
    await loadDossier();
    const html = await buildReport(model, { forPdf: true }); // joint aussi les journaux d'audit
    const body = {
      report_html: html, report_md: reportMarkdown(reportContent(model)),
      title: model.meta.case || "Rapport OSINT", classification: model.meta.class || "", redacted,
      dossier_id: report.id,
      history_ids: [...new Set(model.rows.map((x) => x.history_id).filter(Boolean))],
      dossier_report: { generated_at: new Date().toISOString(), meta: model.meta, rows: model.rows },
      items: reportEntries().map(({ result }) => ({ key: resultKey(result), ancestor_keys: result.ancestor_keys || [] }))
        .filter((item) => item.key),
      // version expurgée : aucune capture (une image ne se masque pas), journaux et dossier masqués ici
      capture_ids: redacted ? [] : [...new Set([
        ...model.rows.flatMap((x) => (x.captures || []).map((c) => c.id)),
        ...[...captures.values()].flat().filter((capture) => capture.imported).map((capture) => capture.id),
      ])],
    };
    if (!redacted && dossier.journals?.length) body.journals = dossier.journals;
    if (redacted) {
      body.journals = model.journals || [];
      const results = reportEntries().map((e) => e.result);
      const masked = redactExport({ targets: reportTargets(), results, framing: model.meta.framing || {},
        notes: model.meta.notes || "", framing_versions: dossier.framing_versions || [], reviews: reviewsFor(results) });
      body.dossier = { framing: masked.framing, framing_versions: masked.framing_versions,
        notes: masked.notes, reviews: masked.reviews };
    }
    const r = await fetch("/api/bundle", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
    });
    if (!r.ok) {
      const d = await r.json().catch(() => ({}));
      throw new Error(typeof d.detail === "string" ? d.detail : `erreur ${r.status}`);
    }
    const fingerprint = r.headers.get("X-Bundle-SHA256") || "";
    const name = /filename="([^"]+)"/.exec(r.headers.get("Content-Disposition") || "")?.[1] || "remise.zip";
    saveBlob(await r.blob(), name);
    await loadDossier();
    note.textContent = `Paquet téléchargé. Empreinte à transmettre par un autre canal que le paquet : ${fingerprint}. `
      + "Le destinataire la vérifie avec « python verifier.py " + name + " » (fichier inclus).";
  } catch (e) {
    note.textContent = `Paquet de remise impossible : ${e.message}`;
  } finally {
    note.hidden = false;
    btn.disabled = false; btn.textContent = label;
  }
}

// relectures des résultats d'un ensemble (exports) : clé -> relecture
function reviewsFor(results) {
  const out = {};
  for (const r of results) {
    const k = resultKey(r);
    if (k && reviews.has(k)) out[k] = reviews.get(k);
  }
  return out;
}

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
    const res = await fetch("/api/reviews", {
      method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
    });
    const d = await res.json();
    if (!res.ok) throw new Error(typeof d.detail === "string" ? d.detail : d.detail?.[0]?.msg || `erreur ${res.status}`);
    if (d.review) reviews.set(key, d.review); else reviews.delete(key);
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
    const r = await fetch("/api/captures");
    if (!r.ok) return;
    const d = await r.json();
    captureAvailable = d.available;
    captures.clear();
    for (const c of d.items) (captures.get(c.result_key) || captures.set(c.result_key, []).get(c.result_key)).push(c);
  } catch {}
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
async function captureResult(r, btn) {
  const label = btn.textContent;
  btn.disabled = true; btn.textContent = "Capture…";
  try {
    const res = await fetch("/api/captures", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url: r.url, result_key: resultKey(r) }),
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
const dossier = { notes: "", framing: {}, expired: false };
let dossierWrite = Promise.resolve(true);
async function loadDossier() {
  try {
    const r = await fetch("/api/dossier");
    if (r.ok) {
      Object.assign(dossier, await r.json());
      renderDossierHistory();
    }
  } catch {}
}
function saveDossier(changes) {
  dossierWrite = dossierWrite.then(() => writeDossier(changes));
  return dossierWrite;
}
async function writeDossier(changes) {
  try {
    const r = await fetch("/api/dossier", {
      method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(changes), keepalive: true,
    });
    if (!r.ok) {
      const d = await r.json().catch(() => ({}));
      throw new Error(d.detail?.[0]?.msg || `erreur ${r.status}`);
    }
    dossier.framing_versions = (await r.json()).framing_versions;
    renderDossierHistory();
    return true;
  } catch (e) {
    const note = $("#report-note");
    if (note) {
      note.textContent = `Dossier non enregistré sur le serveur : ${e.message}`;
      note.hidden = false;
    }
    return false;
  }
}
// « Nouvelle analyse » : notes, cadrage et relectures du dossier sont effacés sur le serveur
async function resetDossier() {
  await dossierWrite;
  const response = await fetch("/api/dossier", { method: "DELETE" }).catch(() => null);
  if (!response?.ok) throw new Error("Effacement impossible. Réessayez lorsque le serveur est disponible.");
  reviews.clear();
  captures.clear();
  Object.assign(dossier, { notes: "", framing: {}, expired: false, framing_versions: [], deliveries: [] });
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
}
function showFramingExpiry() {
  const end = $("#fr-end").value;
  $("#framing-expired").hidden = !(end && end < new Date().toISOString().slice(0, 10));
}
// lit la fiche ; l'enregistre sur le serveur si elle a changé (et si persist)
function readFraming(persist = true) {
  const framing = {};
  for (const [k, id] of Object.entries(FRAMING_FIELDS)) framing[k] = $(id).value.trim();
  framing.end_date = framing.end_date || null;
  const norm = (f) => JSON.stringify(Object.keys(FRAMING_FIELDS).map((k) => f?.[k] || null));
  if (persist && norm(framing) !== norm(dossier.framing)) {
    dossier.framing = framing;
    saveDossier({ framing });
  }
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
  if (!ids.length) return model;
  const journals = (await Promise.all(ids.map(async (id) => {
    try {
      const r = await fetch(`/api/history/${encodeURIComponent(id)}/journal`);
      if (!r.ok) return null;
      const j = await r.json();
      return { id: j.id, target: { type: j.type, value: j.query }, started_at: j.started_at, duration: j.duration,
        journal: j.journal };
    } catch { return null; }
  }))).filter(Boolean);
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
      history_ids: [...new Set(model.rows.map((x) => x.history_id).filter(Boolean))],
      items: reportEntries().map(({ result }) => ({ key: resultKey(result), ancestor_keys: result.ancestor_keys || [] }))
        .filter((item) => item.key),
      // version expurgée : aucune capture (une image ne se masque pas), journaux et dossier masqués ici
      capture_ids: redacted ? [] : [...new Set(model.rows.flatMap((x) => (x.captures || []).map((c) => c.id)))],
    };
    if (redacted) {
      body.journals = model.journals || [];
      const results = reportEntries().map((e) => e.result);
      const masked = redactExport({ targets: reportTargets(), results, framing: dossier.framing || {},
        notes: dossier.notes || "", framing_versions: dossier.framing_versions || [], reviews: reviewsFor(results) });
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

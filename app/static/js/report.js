"use strict";

// ---------- export ----------
function exportJson() {
  const redacted = $("#export-redacted").checked;
  const payload = {
    query: state.query,
    generated_at: new Date().toISOString(),
    modules: state.modules,
    pivots: state.pivots,
    proposed_pivots: state.proposedPivots,
    interrupted: state.interrupted,
    incomplete: state.incomplete,
    results: state.results,
    reviews: reviewsFor(state.results), // relecture de l'analyste : validé / faux positif, motif, note
  };
  const blob = new Blob([JSON.stringify(redacted ? redactExport(payload) : payload, null, 2)], { type: "application/json" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  const safe = (redacted ? "expurge" : state.query?.value || "resultats").replace(/[^\w.@+-]/g, "_");
  a.download = `osint-${safe}-${new Date().toISOString().slice(0, 19).replace(/[:T]/g, "-")}.json`;
  a.click();
  URL.revokeObjectURL(a.href);
}

// ---------- dossier d’enquête ----------
const LEVELS = [
  "1 — Confirmée", "2 — Probablement vraie", "3 — Possiblement vraie",
  "4 — Douteuse", "Trace / archive", "Info",
];
const LEVEL_CLASS = (lv) => lv.startsWith("1") ? "lv1" : lv.startsWith("2") ? "lv2" : lv.startsWith("3") ? "lv3"
  : lv.startsWith("4") ? "lv4" : lv === "Info" ? "lvi" : "lvx";
// niveau de confiance de chaque ligne, dans le vocabulaire des normes d'analyse (élevée / moyenne / faible)
const CONFIDENCE = { lv1: "Élevée", lv2: "Moyenne", lv3: "Faible", lv4: "Très faible", lvx: "Trace", lvi: "Fait technique" };
const LEVEL_MEANING = {
  lv1: "Rattaché à la cible par une source directe ou par au moins deux sources indépendantes qui concordent.",
  lv2: "Un indice fort (même pseudo, même nom ou même avatar) sans second recoupement indépendant.",
  lv3: "Trouvé par une seule source, sans lien explicite avec la cible : hypothèse à confirmer.",
  lv4: "Des éléments contredisent le rattachement : non retenu sauf élément nouveau.",
  lvx: "Absence constatée ou ancienne trace (archive) : utile pour la chronologie, pas pour l'identité.",
  lvi: "Donnée publiée par une source de référence (DNS, registre, annuaire), sans interprétation.",
};

function defaultLevel(r) {
  if (r.category === "info") return "Info";
  const b = bucket(r);
  if (b === "rejected") return "4 — Douteuse";
  if (b === "confirmed") return "1 — Confirmée";
  if (b === "probable") return "2 — Probablement vraie";
  if (b === "notfound") return "Trace / archive";
  return "3 — Possiblement vraie";
}
function defaultEvidence(r) {
  const rv = reviewOf(r);
  if (rv?.verdict === "false_positive") return `Faux positif : ${rv.reason}`;
  if (rv?.verdict === "validated") return `Validé par l'analyste : ${rv.reason}`;
  return r.confirmation_reason || (r.via ? "via " + r.via : "") || "";
}
function addToReport(r) {
  const q = state.query ? { value: state.query.value, type: state.query.type } : null;
  // date de collecte : celle de la recherche qui a produit le résultat (traçabilité)
  const item = { result: r, query: q, at: r.collected_at || null, history_id: state.historyId };
  report.items.set(reportKey(r), item);
  if (!state.done) state.pendingReport?.add(item);
}
function reportEntries() {
  return [...report.items.values()];
}
// compteur du bouton « Rapport » de l'écran Enquête (absent des autres écrans)
function updateReportBtn() {
  const count = $("#report-count"), btn = $("#report-btn");
  if (count) count.textContent = report.items.size;
  if (btn) btn.disabled = false;
}
// niveau et preuve d'une ligne : ceux saisis par l'analyste, sinon les valeurs par défaut
const entryLevel = (it) => it.level || defaultLevel(it.result);
const entryEvidence = (it) => (it.evidence ?? defaultEvidence(it.result)).trim();
// déplace un élément du dossier de `delta` places (l'ordre du dossier est celui du rapport)
function moveReportItem(key, delta) {
  const entries = [...report.items.entries()];
  const i = entries.findIndex(([k]) => k === key);
  const j = i + delta;
  if (i < 0 || j < 0 || j >= entries.length) return false;
  [entries[i], entries[j]] = [entries[j], entries[i]];
  report.items.clear();
  for (const [k, v] of entries) report.items.set(k, v);
  saveReport();
  return true;
}
// place l'élément `key` juste avant `beforeKey` (null : à la fin) ; glisser-déposer
function placeReportItem(key, beforeKey) {
  if (key === beforeKey || !report.items.has(key)) return false;
  const moved = report.items.get(key);
  const entries = [...report.items.entries()].filter(([k]) => k !== key);
  const at = beforeKey == null ? entries.length : entries.findIndex(([k]) => k === beforeKey);
  entries.splice(at < 0 ? entries.length : at, 0, [key, moved]);
  report.items.clear();
  for (const [k, v] of entries) report.items.set(k, v);
  saveReport();
  return true;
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

// brouillon de synthèse exécutive : l'essentiel d'abord, avec le niveau de confiance
function draftSummary(entries, targets) {
  const cls = (e) => LEVEL_CLASS(e.level || defaultLevel(e.result));
  const acc = entries.filter((e) => e.result.category === "account");
  const high = acc.filter((e) => cls(e) === "lv1"), mid = acc.filter((e) => cls(e) === "lv2");
  const low = entries.filter((e) => ["lv3", "lv4"].includes(cls(e)));
  const names = (xs) => xs.slice(0, 6).map((e) => e.result.platform).join(", ") + (xs.length > 6 ? "…" : "");
  const pivots = new Set(entries.map((e) => e.result.via).filter(Boolean));
  if (!entries.length) return "";
  return [
    targets.length ? `Point(s) d'entrée : ${targets.map((t) => `${(TYPE_LABEL[t.type] || "cible").toLowerCase()} « ${t.value} »`).join(", ")}.` : "",
    high.length ? `${high.length} compte(s) rattaché(s) avec une confiance élevée : ${names(high)}.`
      : "Aucun compte n'est rattaché avec une confiance élevée.",
    mid.length ? `${mid.length} compte(s) avec une confiance moyenne : ${names(mid)}.` : "",
    pivots.size ? `L'enquête a rebondi sur ${pivots.size} identifiant(s) découvert(s) en cours de route (voir l'analyse des liens).` : "",
    low.length ? `${low.length} piste(s) restent des hypothèses à confirmer.` : "",
    high.length + mid.length >= 2 ? "Reliés entre eux, ces comptes suffisent à reconstituer une partie de l'identité en ligne de la cible." : "",
  ].filter(Boolean).join(" ");
}

const REPORT_META_FIELDS = { case: "#rm-case", question: "#rm-question", client: "#rm-client",
  analyst: "#rm-analyst", class: "#rm-class", analysis: "#rm-analysis", reco: "#rm-reco" };
const DEFAULT_RECO = [
  "Restreindre la visibilité des informations personnelles exposées.",
  "Dissocier les pseudonymes entre plateformes pour casser la chaîne de pivots.",
  "Sensibiliser la personne au risque d'ingénierie sociale lié à l'exposition croisée.",
].join("\n");
function readReportMeta() {
  return dossier.meta || {};
}
// remplit l'en-tête, les textes et la fiche de cadrage de l'écran Rapport
function loadReportMeta() {
  const meta = readReportMeta();
  const main = reportTargets().map((t) => t.value).join(", ") || state.query?.value || "";
  $("#rm-case").value = meta.case || (main ? "Investigation — " + main : "Investigation OSINT");
  $("#rm-question").value = meta.question || (main ? `Quelles informations publiques permettent de relier « ${main} » à une personne ?` : "");
  $("#rm-client").value = meta.client || "";
  $("#rm-analyst").value = meta.analyst || "";
  $("#rm-class").value = meta.class || "Interne — TLP:AMBER";
  $("#rm-analysis").value = meta.analysis || "";
  $("#rm-notes").value = dossier.notes || "";
  $("#rm-reco").value = meta.reco ?? DEFAULT_RECO;
  // synthèse : celle de l'analyste si elle l'a modifiée, sinon le brouillon automatique (tenu à jour)
  const auto = draftSummary(reportEntries(), reportTargets());
  $("#rm-summary").value = meta.summary && meta.summary !== meta.summaryAuto ? meta.summary : auto;
  $("#rm-summary").dataset.auto = meta.summary && meta.summary !== meta.summaryAuto ? (meta.summaryAuto || "") : auto;
  delete $("#rm-summary").dataset.ai;
  delete $("#rm-analysis").dataset.ai;
  if (meta.summaryAi) $("#rm-summary").dataset.ai = "true";
  if (meta.analysisAi) $("#rm-analysis").dataset.ai = "true";
  markReportAI();
  fillFraming();
}

function markReportAI() {
  $("#ai-report-origin").hidden = !["#rm-summary", "#rm-analysis"].some((id) => $(id).dataset.ai && $(id).value.trim());
}
// brouillon de synthèse recalculé quand le dossier change, sauf si l'analyste a réécrit la synthèse
function refreshSummaryDraft() {
  const box = $("#rm-summary");
  const auto = draftSummary(reportEntries(), reportTargets());
  if (box.value.trim() === (box.dataset.auto || "").trim()) box.value = auto;
  box.dataset.auto = auto;
}

// modèle du rapport : en-tête et textes (champs de l'écran Rapport) + lignes du dossier, dans son ordre.
// persist : enregistre aussi l'en-tête (ce navigateur), les notes et la fiche de cadrage (serveur).
function reportModel({ persist = true, redacted = $("#report-redacted").checked } = {}) {
  persist = persist && !report.archived && Boolean(report.id);
  const meta = {};
  for (const [k, id] of Object.entries(REPORT_META_FIELDS)) meta[k] = $(id).value.trim();
  meta.summary = $("#rm-summary").value.trim();
  meta.notes = $("#rm-notes").value.trim();
  meta.framing = readFraming(false);
  if (persist) {
    const { notes, framing, ...fields } = meta;
    const saved = { ...fields, summaryAuto: ($("#rm-summary").dataset?.auto || "").trim(),
      summaryAi: Boolean($("#rm-summary").dataset?.ai && meta.summary),
      analysisAi: Boolean($("#rm-analysis").dataset?.ai && meta.analysis) };
    const changes = {};
    if (JSON.stringify(saved) !== JSON.stringify(dossier.meta)) changes.meta = saved;
    if (framingChanged(framing)) changes.framing = framing;
    if (notes !== dossier.notes) changes.notes = notes;
    if (Object.keys(changes).length) saveDossier(changes);
  }
  const rows = reportEntries().map((it) => ({
    result: it.result,
    query: it.query,
    at: it.result.collected_at || it.at || null,
    level: entryLevel(it),
    evidence: entryEvidence(it),
    review: reviewOf(it.result),
    rejected_origin: fromRejected(it.result),
    history_id: it.history_id || null,
    captures: capturesOf(it.result).map(({ id, url, final_url, status, captured_at, png_sha256, html_sha256 }) =>
      ({ id, url, final_url, status, captured_at, png_sha256, html_sha256 })),
  }));
  const model = { meta, rows };
  return redacted ? redactExport(model) : model;
}

// export JSON du dossier (lignes, niveaux, preuves, relectures, en-tête) ; expurgé ou non
function exportDossierJson(redacted) {
  const model = reportModel({ redacted });
  const payload = { generated_at: new Date().toISOString(), ...model };
  const blob = new Blob([JSON.stringify(payload, null, 2)], { type: "application/json" });
  const t = redacted ? "expurge" : reportTargets()[0]?.value || "dossier";
  saveBlob(blob, `dossier-osint-${t.replace(/[^\w.@+-]/g, "_")}-${new Date().toISOString().slice(0, 10)}.json`);
}

// ---------- contenu du rapport : un seul modèle, deux rendus (HTML / PDF et Markdown) ----------
// Texte enrichi : chaîne, tableau, ou { t, href, mono, small, mark, logo, ref, br }.
// Blocs : { h3 }, { p }, { ul }, { kv }, { table: { head, rows } }, { figures }, { graph }, { photo }, { note }.

const fmtWhen = (iso) => iso ? new Date(iso).toLocaleString("fr-FR", { dateStyle: "short", timeStyle: "short" }) : "date non notée";
const fmtDay = (iso) => iso ? new Date(iso).toLocaleDateString("fr-FR", { dateStyle: "long" }) : "";
const DATE_RE = /^(\d{4})-(\d{2})(?:-(\d{2}))?/;
const CHRONO_SKIP = new Set(["naissance"]); // minimisation : pas de date personnelle dans la chronologie

function blobToDataUrl(blob) {
  return new Promise((res, rej) => {
    const fr = new FileReader();
    fr.onload = () => res(fr.result); fr.onerror = rej;
    fr.readAsDataURL(blob);
  });
}
async function fetchDataUrl(url, opts) {
  await termsAccepted;
  const r = await fetch(url, opts);
  if (!r.ok) throw new Error(`HTTP ${r.status}`);
  const b = await r.blob();
  if (!b.type.startsWith("image/") || b.size > 512 * 1024) throw new Error("pas une image");
  return blobToDataUrl(b);
}
// logos en data: URL, lus sur ce serveur (/api/icon), gardés pour la session
const iconDataCache = new Map();
function iconData(d) {
  if (!iconDataCache.has(d)) iconDataCache.set(d, fetchDataUrl(iconUrl(d)).catch(() => null));
  return iconDataCache.get(d);
}

// ce que le dossier dit de la personne : seulement les comptes de confiance élevée ou moyenne
function reportProfile(items) {
  const facts = new Map(); // libellé -> Map(valeur -> Set(références))
  const add = (label, value, sid) => {
    if (value == null || value === "" || typeof value === "object") return;
    const v = String(value).trim();
    if (!v) return;
    if (!facts.has(label)) facts.set(label, new Map());
    const m = facts.get(label);
    (m.get(v) || m.set(v, new Set()).get(v)).add(sid);
  };
  let photo = null;
  for (const x of items) {
    const d = x.result.data || {};
    NAME_KEYS.forEach((k) => add("Nom", d[k], x.sid));
    if (d.username) add("Pseudos", d.username, x.sid);
    if (d.email) add("Emails", d.email, x.sid);
    Object.entries(FACT_KEYS).forEach(([k, label]) => add(label, d[k], x.sid));
    if (!photo) photo = PHOTO_KEYS.map((k) => d[k]).find((u) => u && safeUrl(u)) || null;
  }
  return { facts, photo };
}

// graphe des liens (confiance élevée à faible), en SVG autonome
function reportGraphSvg(items, label, icons) {
  const kept = items.filter((x) => x.result.category === "account" && x.result.exists && ["lv1", "lv2", "lv3"].includes(x.cls));
  if (!kept.length) return "";
  const clsOf = new Map(kept.map((x) => [x.result, x.cls]));
  const g = document.createElementNS(SVG_NS, "svg");
  g.setAttribute("xmlns", SVG_NS);
  g.setAttribute("viewBox", "0 0 1000 560");
  drawGraph(g, kept.map((x) => x.result), label, {
    icon: (d) => icons.get(d) || null,
    maybe: (r) => clsOf.get(r) === "lv3",
  });
  return new XMLSerializer().serializeToString(g);
}

// « pseudo c-quarante (Gravatar) » -> { kind, value, source }
function parseVia(via) {
  const m = /^\s*(\w+)\s+(.*?)\s*(?:\(([^)]*)\))?\s*$/.exec(via || "");
  return m ? { kind: m[1], value: m[2], source: m[3] || "" } : { kind: "", value: via, source: "" };
}

function reportContent({ meta, rows, journals }, { icons = new Map(), photo = null } = {}) {
  const items = rows.map((x, i) => ({ ...x, cls: LEVEL_CLASS(x.level), sid: `S${i + 1}` }));
  const targets = [], seenT = new Set();
  for (const { query } of items) {
    if (query?.value && !seenT.has(query.value)) { seenT.add(query.value); targets.push(query); }
  }
  const subject = targets.map((t) => t.value).join(", ") || "—";
  const isAcc = (x) => x.result.category === "account";
  const facts = items.filter((x) => isAcc(x) && ["lv1", "lv2"].includes(x.cls));
  const hypotheses = items.filter((x) => ["lv3", "lv4"].includes(x.cls));
  const others = items.filter((x) => !facts.includes(x) && !hypotheses.includes(x));
  const conf = (x) => [{ mark: x.cls }, { t: CONFIDENCE[x.cls] }];
  const ref = (x) => ({ ref: x.sid });
  const plat = (x) => [{ logo: x.result }, { t: x.result.platform }];
  const account = (x) => [
    x.result.data?.username ? [{ t: x.result.data.username, mono: true }, { br: true }] : "",
    x.result.url && safeUrl(x.result.url) ? { t: x.result.url, href: x.result.url, small: true } : { t: "—" },
    x.result.created_at ? [{ br: true }, `Créé vers ${fmtDay(x.result.created_at)}`] : "",
  ];
  const dates = items.map((x) => x.at).filter(Boolean).sort();
  const sections = [];

  // 1. synthèse exécutive
  sections.push({ title: "Synthèse exécutive", blocks: [
    { figures: [
      [facts.filter((x) => x.cls === "lv1").length, "Confiance élevée", "lv1"],
      [facts.filter((x) => x.cls === "lv2").length, "Confiance moyenne", "lv2"],
      [hypotheses.length, "Hypothèses", "lv3"],
      [others.length, "Autres éléments", "lvi"],
      [items.length, "Sources citées", ""],
    ] },
    meta.summary ? { p: meta.summary } : null,
  ] });

  // 2. périmètre et méthode
  const modules = [...new Set(items.flatMap((x) => x.result.module.split(/,\s*/).map((m) => m.split(" ·")[0].trim())))].sort();
  sections.push({ title: "Périmètre et méthode", blocks: [
    { kv: [
      meta.question ? ["Question de départ", meta.question] : null,
      ["Points d'entrée", targets.map((t, i) => [i ? ", " : "", { t: `${TYPE_LABEL[t.type] || "Cible"} ` }, { t: t.value, mono: true }])],
      ["Période de collecte", dates.length ? (fmtWhen(dates[0]) === fmtWhen(dates[dates.length - 1])
        ? fmtWhen(dates[0]) : `du ${fmtWhen(dates[0])} au ${fmtWhen(dates[dates.length - 1])}`) : "non notée"],
      meta.client ? ["Commanditaire", meta.client] : null,
      ...framingRows(meta.framing),
      ["Outil", ["PANDITE, modules ", { t: modules.join(", "), mono: true }]],
    ].filter(Boolean) },
    { h3: "Méthode" },
    { ul: [
      "Sources ouvertes uniquement : profils publics, DNS, certificats, archives web, annuaires. Aucune base de données volée, aucune connexion à un compte qui n'appartient pas à l'analyste.",
      "Recoupement : un compte n'est retenu avec une confiance élevée que si une source directe le rattache à la cible (Gravatar, GHunt, LastPass) ou si deux modules indépendants le trouvent sur la même plateforme. Une seule source ne suffit jamais à une conclusion.",
      "Pivots : les identifiants les mieux étayés peuvent être relancés automatiquement. La chaîne des relances est détaillée dans l'analyse.",
      "Chaque ligne a été relue par l'analyste, qui en a fixé le niveau de confiance (échelle en annexe) et la preuve du lien ; les résultats écartés comme faux positifs le sont avec leur motif.",
    ] },
    { h3: "Limites" },
    { ul: [
      "Un compte non trouvé ne prouve pas son absence : des sites bloquent les requêtes automatiques ou ne répondent pas à temps.",
      "Les pages citées sont vivantes et peuvent changer : l'annexe A donne pour chacune la date de consultation et un lien vers ses archives web.",
      "Minimisation : seules les données utiles à la question figurent dans ce rapport.",
    ] },
  ] });

  // 3. faits établis
  const prof = reportProfile(facts);
  const factBlocks = [];
  if (prof.facts.size) {
    const order = ["Nom", "Pseudos", "Emails", ...new Set(Object.values(FACT_KEYS))];
    const labels = [...prof.facts.keys()].sort((a, b) => order.indexOf(a) - order.indexOf(b));
    factBlocks.push({ h3: "Identité" }, photo ? { photo } : null, { kv: labels.map((label) => [label,
      [...prof.facts.get(label)].map(([v, sids], i) => [i ? { br: true } : "", { t: v },
        ...[...sids].flatMap((s) => [" ", { ref: s }])])]) });
  }
  if (facts.length) {
    const sorted = [...facts].sort((a, b) => a.cls.localeCompare(b.cls) || a.result.platform.localeCompare(b.result.platform));
    factBlocks.push({ h3: "Comptes rattachés" }, { table: {
      head: ["Plateforme", "Compte", "Confiance", "Preuve du lien", "Source"],
      rows: sorted.map((x) => [plat(x), account(x), conf(x), x.evidence || "—", ref(x)]),
    } });
  }
  if (others.length) {
    factBlocks.push({ h3: "Autres éléments" }, { table: {
      head: ["Élément", "Données", "Nature", "Source"],
      rows: others.map((x) => [plat(x),
        dataPairs(x.result).slice(0, 8).map(([k, v], i) => [i ? { br: true } : "", { t: `${k} : `, small: true },
          v.length > 160 ? v.slice(0, 159) + "…" : v]),
        conf(x), ref(x)]),
    } });
  }
  const events = [];
  for (const x of [...facts, ...others]) {
    for (const [k, v] of Object.entries(x.result.data || {})) {
      if (k.startsWith("_") || CHRONO_SKIP.has(k) || typeof v !== "string" || !DATE_RE.test(v)) continue;
      events.push({ date: v.slice(0, 10), what: `${FIELD_LABEL[k] || k} · ${x.result.platform}`, sid: x.sid });
    }
  }
  for (const d of new Set(dates.map((x) => x.slice(0, 10)))) events.push({ date: d, what: "Collecte des sources pour ce rapport" });
  if (events.length > 1) {
    events.sort((a, b) => a.date.localeCompare(b.date));
    factBlocks.push({ h3: "Chronologie" }, { table: {
      head: ["Date", "Événement", "Source"],
      rows: events.slice(0, 40).map((e) => [{ t: e.date, mono: true }, e.what, e.sid ? { ref: e.sid } : "—"]),
    } });
  }
  if (!factBlocks.length) factBlocks.push({ p: "Aucun élément n'atteint une confiance moyenne : voir les hypothèses." });
  sections.push({ title: "Faits établis", blocks: factBlocks });

  // 4. analyse et hypothèses
  const graph = reportGraphSvg(items, subject, icons);
  const hubs = new Map();
  for (const x of items) {
    if (isAcc(x) && x.result.via) (hubs.get(x.result.via) || hubs.set(x.result.via, []).get(x.result.via)).push(x);
  }
  const analysis = [];
  if (graph || hubs.size) {
    analysis.push({ h3: "Liens entre les comptes" });
    if (graph) analysis.push({ graph });
    if (hubs.size) {
      analysis.push({ ul: [...hubs].map(([via, xs]) => {
        const v = parseVia(via);
        return [{ t: v.value, mono: true }, ` (${v.kind}${v.source ? `, découvert par ${v.source}` : ""}) → `,
          ...xs.flatMap((x, i) => [i ? ", " : "", x.result.platform, " ", { ref: x.sid }]),
          xs.some((x) => x.rejected_origin) ? ` · ${REJECTED_ORIGIN}` : ""];
      }) });
    }
  }
  if (hypotheses.length) {
    analysis.push({ h3: "Hypothèses à confirmer" }, { table: {
      head: ["Plateforme", "Compte", "Confiance", "Ce qui la fonde", "Pour confirmer", "Source"],
      rows: hypotheses.map((x) => [plat(x), account(x), conf(x),
        x.evidence || x.result.confirmation_reason || "Une seule source",
        x.cls === "lv4" ? "Non retenu sauf élément nouveau."
          : "Chercher un lien explicite avec un compte établi : lien dans la bio, même avatar, même nom affiché.",
        ref(x)]),
    } });
  }
  if (meta.analysis) {
    analysis.push({ h3: "Analyse" }, ...meta.analysis.split(/\n{2,}/).map((p) => ({ p: p.trim() })));
  }
  if (meta.notes) {
    analysis.push({ h3: "Notes du dossier" }, ...meta.notes.split(/\n{2,}/).map((p) => ({ p: p.trim() })));
  }
  if (analysis.length) sections.push({ title: "Analyse et hypothèses", blocks: analysis });

  // 5. recommandations
  if (meta.reco) sections.push({ title: "Recommandations", blocks: [{ ul: meta.reco.split("\n").map((l) => l.trim()).filter(Boolean) }] });

  // annexes
  const annexes = [
    ...(items.some((x) => x.rejected_origin) ? [{ title: "Éléments à revoir", blocks: [{ ul:
      items.filter((x) => x.rejected_origin).map((x) => [ref(x), " ", x.result.platform, ` · ${REJECTED_ORIGIN}`]),
    }] }] : []),
    { title: "Journal des sources", blocks: [{ table: {
      head: ["Réf.", "Élément", "URL probante", "Module", "Collecte (UTC)", "Archives"],
      rows: items.map((x) => {
        const address = x.result.evidence_url === undefined ? x.result.url : x.result.evidence_url;
        const u = address && safeUrl(address);
        const archive = x.result.url && safeUrl(x.result.url);
        const label = [x.result.platform, availabilityLabel(x.result)].filter(Boolean).join(" · ");
        return [{ t: x.sid, anchor: x.sid, mono: true }, label,
          u ? { t: address, href: u, small: true } : "—", { t: x.result.module, mono: true },
          x.result.collected_at || fmtWhen(x.at),
          archive ? { t: "Wayback", href: `https://web.archive.org/web/*/${archive}`, small: true } : "—"];
      }),
    } }] },
    ...(items.some((x) => x.review) ? [{ title: "Relecture de l'analyste", blocks: [{ table: {
      head: ["Réf.", "Élément", "Décision", "Motif", "Note"],
      rows: items.filter((x) => x.review).map((x) => [ref(x), plat(x),
        { validated: "Validé", false_positive: "Faux positif" }[x.review.verdict] || "Non tranché",
        x.review.reason || "—", x.review.note || "—"]),
    } }] }] : []),
    ...(items.some((x) => x.captures?.length) ? [{ title: "Captures de preuve", blocks: [
      { p: "Copies d'écran (PNG) et HTML des pages, faites à la demande de l'analyste. L'empreinte SHA-256 permet de vérifier qu'une pièce n'a pas été modifiée (pièces jointes dans le paquet de remise)." },
      { table: {
        head: ["Réf.", "Élément", "Page (finale)", "Capture (UTC)", "SHA-256"],
        rows: items.flatMap((x) => (x.captures || []).map((c) => [ref(x), plat(x),
          [{ t: c.url, mono: true, small: true }, c.final_url && c.final_url !== c.url ? [" → ", { t: c.final_url, mono: true, small: true }] : "",
            ` (HTTP ${c.status ?? "?"})`],
          { t: c.captured_at, mono: true },
          [{ t: `PNG ${c.png_sha256}`, mono: true, small: true }, { br: true }, { t: `HTML ${c.html_sha256}`, mono: true, small: true }]])),
      } }] }] : []),
    ...(journals?.length ? [{ title: "Journal d'audit de la collecte", blocks: journalBlocks(journals) }] : []),
    { title: "Échelle de confiance", blocks: [{ table: {
      head: ["Niveau", "Confiance", "Signification"],
      rows: LEVELS.map((lv) => { const c = LEVEL_CLASS(lv); return [lv, [{ mark: c }, { t: CONFIDENCE[c] }], LEVEL_MEANING[c]]; }),
    } }] },
    { title: "Lexique", blocks: [{ kv: [
      ["OSINT", "Renseignement en sources ouvertes : informations publiques, accessibles sans autorisation particulière."],
      ["Pivot", "Identifiant découvert pendant l'enquête (pseudo, email) puis recherché à son tour."],
      ["Recoupement", "Confirmation d'un fait par une seconde source indépendante de la première."],
      ["Wayback Machine", "Archives du web (archive.org) : versions passées d'une page, datées."],
      ["TLP", "Traffic Light Protocol : règle de diffusion du document (CLEAR, GREEN, AMBER, RED)."],
    ] }] },
  ];

  annexes.forEach((a, i) => { a.title = `${String.fromCharCode(65 + i)}. ${a.title}`; });
  return { meta, subject, targets, sections, annexes, date: new Date().toLocaleString("fr-FR", { dateStyle: "long", timeStyle: "short" }) };
}

// ---------- rendu HTML (aperçu et PDF) ----------
function inlineHtml(x, logo) {
  if (x == null || x === "") return "";
  if (Array.isArray(x)) return x.map((y) => inlineHtml(y, logo)).join("");
  if (typeof x !== "object") return esc(x);
  if (x.br) return "<br>";
  if (x.ref) return `<a class="ref" href="#${esc(x.ref)}">${esc(x.ref)}</a>`;
  let s = esc(x.t ?? "");
  if (x.mono) s = `<span class="mono">${s}</span>`;
  const u = x.href && safeUrl(x.href);
  if (u) s = `<a href="${esc(u)}">${s}</a>`;
  if (x.small) s = `<span class="src">${s}</span>`;
  if (x.anchor) s = `<span id="${esc(x.anchor)}">${s}</span>`;
  if (x.mark) s = `<i class="mark ${x.mark}"></i>${s}`;
  if (x.logo) s = logo(x.logo) + s;
  return s;
}
function blocksHtml(blocks, logo) {
  const I = (x) => inlineHtml(x, logo);
  return blocks.filter(Boolean).map((b) => {
    if (b.h3) return `<h3>${esc(b.h3)}</h3>`;
    if (b.p) return `<p>${I(b.p)}</p>`;
    if (b.ul) return `<ul>${b.ul.map((li) => `<li>${I(li)}</li>`).join("")}</ul>`;
    if (b.kv) return `<table class="kv"><tbody>${b.kv.map(([k, v]) => `<tr><th>${esc(k)}</th><td>${I(v)}</td></tr>`).join("")}</tbody></table>`;
    if (b.table) return `<table><thead><tr>${b.table.head.map((h) => `<th>${esc(h)}</th>`).join("")}</tr></thead>
      <tbody>${b.table.rows.map((r) => `<tr>${r.map((c) => `<td>${I(c)}</td>`).join("")}</tr>`).join("")}</tbody></table>`;
    if (b.figures) return `<div class="figures">${b.figures.map(([n, label, cls]) =>
      `<div><span>${cls ? `<i class="mark ${cls}"></i>` : ""}${esc(label)}</span><b>${n}</b></div>`).join("")}</div>`;
    if (b.graph) return `<figure class="graph">${b.graph}<figcaption><span><i class="mark lv1"></i>Confiance élevée ou moyenne</span>
      <span><i class="mark lv3"></i>Hypothèse</span><span><i class="hub"></i>Identifiant relancé</span></figcaption></figure>`;
    if (b.photo) return `<img class="photo" src="${esc(b.photo)}" alt="" width="72" height="72">`;
    return "";
  }).join("\n");
}

function reportHtml(c, icons) {
  const logo = (r) => {
    const d = domainOf(r), src = d && icons.get(d);
    return src ? `<img class="logo" src="${esc(src)}" alt="">`
      : `<span class="logo ph">${esc(r.platform.replace(/^(www\.|dns )/i, "").charAt(0).toUpperCase())}</span>`;
  };
  const metaRows = [["Cas", c.meta.case], ["Commanditaire", c.meta.client], ["Analyste", c.meta.analyst], ["Date", c.date]]
    .filter(([, v]) => v);
  return `<!doctype html><html lang="fr"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Rapport OSINT — ${esc(c.subject)}</title>
<style>${REPORT_CSS}</style></head><body>
  <header class="cover">
    <div class="topline"><span><b>PANDITE</b> · Rapport d'investigation OSINT</span>${c.meta.class ? `<span class="tlp">${esc(c.meta.class)}</span>` : ""}</div>
    <div class="kind">${c.targets.length > 1 ? "Points d'entrée" : esc(TYPE_LABEL[c.targets[0]?.type] || "Cible")}</div>
    <h1>${esc(c.subject)}</h1>
    <dl class="meta">${metaRows.map(([k, v]) => `<div><dt>${esc(k)}</dt><dd>${esc(v)}</dd></div>`).join("")}</dl>
  </header>
  <main>
  ${c.sections.map((s, i) => `<section><h2><span class="no">${i + 1}</span>${esc(s.title)}</h2>${blocksHtml(s.blocks, logo)}</section>`).join("")}
  <section class="annexes"><h2><span class="no">—</span>Annexes</h2>
  ${c.annexes.map((s) => `<h3 class="annex">${esc(s.title)}</h3>${blocksHtml(s.blocks, logo)}`).join("")}</section>
  </main>
  <footer>Généré par PANDITE le ${esc(c.date)} · sources ouvertes · usage légal : soi-même, personnes consentantes, missions autorisées, CTF.</footer>
</body></html>`;
}

// ---------- rendu Markdown ----------
const mdEsc = (s) => String(s ?? "").replace(/\s*\n\s*/g, " ").replace(/([\\`*_[\]|<>#])/g, "\\$1");
const mdUrl = (u) => u.replace(/[()\s<>]/g, (c) => encodeURIComponent(c));
function inlineMd(x) {
  if (x == null || x === "") return "";
  if (Array.isArray(x)) return x.map(inlineMd).join("");
  if (typeof x !== "object") return mdEsc(x);
  if (x.br) return "<br>";
  if (x.ref) return x.ref;
  if (x.mark && x.t == null) return "";
  let s = x.mono ? "`" + String(x.t ?? "").replace(/`/g, "'") + "`" : mdEsc(x.t);
  const u = x.href && safeUrl(x.href);
  if (u) s = `[${s}](${mdUrl(u)})`;
  return s;
}
function blocksMd(blocks) {
  return blocks.filter(Boolean).map((b) => {
    if (b.h3) return `### ${b.h3}`;
    if (b.p) return inlineMd(b.p);
    if (b.ul) return b.ul.map((li) => `- ${inlineMd(li)}`).join("\n");
    if (b.kv) return `| | |\n|---|---|\n${b.kv.map(([k, v]) => `| **${mdEsc(k)}** | ${inlineMd(v)} |`).join("\n")}`;
    if (b.table) return `| ${b.table.head.map(mdEsc).join(" | ")} |\n|${b.table.head.map(() => "---").join("|")}|\n`
      + b.table.rows.map((r) => `| ${r.map(inlineMd).join(" | ")} |`).join("\n");
    if (b.figures) return `| ${b.figures.map(([, l]) => mdEsc(l)).join(" | ")} |\n|${b.figures.map(() => "---:").join("|")}|\n| ${b.figures.map(([n]) => n).join(" | ")} |`;
    if (b.graph) return "_Le graphe des liens figure dans la version PDF ; la chaîne des pivots est détaillée ci-dessous._";
    return "";
  }).filter(Boolean).join("\n\n");
}
function reportMarkdown(c) {
  const meta = [["Classification", c.meta.class], ["Cas", c.meta.case], ["Commanditaire", c.meta.client],
    ["Analyste", c.meta.analyst], ["Date", c.date]].filter(([, v]) => v);
  return [
    `# Rapport d'investigation OSINT — ${mdEsc(c.subject)}`,
    `| | |\n|---|---|\n${meta.map(([k, v]) => `| **${k}** | ${mdEsc(v)} |`).join("\n")}`,
    ...c.sections.map((s, i) => `## ${i + 1}. ${s.title}\n\n${blocksMd(s.blocks)}`),
    "## Annexes",
    ...c.annexes.map((s) => `### ${s.title}\n\n${blocksMd(s.blocks)}`),
    `---\n\n_Généré par PANDITE le ${mdEsc(c.date)} · sources ouvertes · usage légal : soi-même, personnes consentantes, missions autorisées, CTF._`,
  ].join("\n\n") + "\n";
}

// logos et photo intégrés : le rapport tient en un seul fichier, le PDF se fabrique sans réseau
async function buildReport(model, { includePhoto }) {
  await attachJournals(model);
  const domains = [...new Set(model.rows.map((x) => domainOf(x.result)).filter(Boolean))];
  const icons = new Map(await Promise.all(domains.map(async (d) => [d, await iconData(d)])));
  const photoUrl = includePhoto && reportProfile(model.rows.filter((x) => x.result.category === "account" && /^[12]/.test(x.level))).photo;
  let photo = null;
  if (photoUrl) {
    photo = await fetchDataUrl(photoUrl, { mode: "cors", referrerPolicy: "no-referrer" })
      .catch(() => null);
  }
  return reportHtml(reportContent(model, { icons, photo }), icons);
}

const REPORT_CSS = `
  @page { size: A4; margin: 16mm 14mm 18mm; }
  :root { --text:#18181b; --text-2:#52525b; --text-3:#71717a; --line:#e4e4e7; --raised:#f4f4f5;
    --accent:#a35f00; --ok:#15803d; --maybe:#2f5fb3; --danger:#b42318; }
  * { box-sizing: border-box; }
  html { background: #e9e9e7; }
  body { max-width: 210mm; margin: 32px auto; padding: 18mm 16mm; background: #fff; color: var(--text);
    font: 13px/1.55 ui-sans-serif, system-ui, "Segoe UI", Roboto, Arial, sans-serif; box-shadow: 0 8px 32px rgba(0,0,0,.12); }
  @media print { html { background: none; } body { margin: 0; padding: 0; max-width: none; box-shadow: none; } }
  .mono, .g-hub text, .g-center text { font-family: ui-monospace, "Cascadia Mono", Consolas, monospace; }
  a { color: var(--text); text-decoration-color: #a1a1aa; text-underline-offset: 2px; word-break: break-all; }
  a.ref { font-family: ui-monospace, Consolas, monospace; font-size: 10px; color: var(--accent); text-decoration: none;
    border: 1px solid #ecd9bd; border-radius: 3px; padding: 0 3px; word-break: normal; white-space: nowrap; }
  .cover { border-bottom: 2px solid var(--text); padding-bottom: 16px; margin-bottom: 8px; }
  .topline { display: flex; justify-content: space-between; align-items: center; font-size: 11px; color: var(--text-3); }
  .topline b { color: var(--accent); letter-spacing: .08em; }
  .tlp { border: 1px solid var(--accent); color: var(--accent); border-radius: 4px; padding: 1px 6px; }
  .kind { margin-top: 24px; font-size: 12px; color: var(--text-3); }
  h1 { margin: 2px 0 0; font: 500 26px/1.2 ui-monospace, "Cascadia Mono", Consolas, monospace; word-break: break-all; }
  dl.meta { display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px 24px; margin: 16px 0 0; }
  dl.meta dt { font-size: 11px; color: var(--text-3); } dl.meta dd { margin: 0; }
  h2 { display: flex; gap: 10px; align-items: baseline; margin: 28px 0 12px; font-size: 16px; font-weight: 600; break-after: avoid; }
  h2 .no { color: var(--accent); font-family: ui-monospace, Consolas, monospace; font-size: 13px; }
  h3 { margin: 18px 0 6px; font-size: 13px; font-weight: 600; break-after: avoid; }
  .annexes { font-size: 12px; } h3.annex { font-size: 13px; margin-top: 20px; }
  p { margin: 8px 0; } ul { margin: 6px 0; padding-left: 18px; } li { margin: 3px 0; }
  .figures { display: grid; grid-template-columns: repeat(5, 1fr); margin-bottom: 12px; border: 1px solid var(--line); border-radius: 8px; break-inside: avoid; }
  .figures div { padding: 10px 12px; } .figures div + div { border-left: 1px solid var(--line); }
  .figures span { display: flex; align-items: center; font-size: 11px; color: var(--text-2); }
  .figures b { display: block; margin-top: 2px; font-size: 22px; font-weight: 500; font-variant-numeric: tabular-nums; }
  table { width: 100%; border-collapse: collapse; font-size: 12px; margin: 4px 0 8px; }
  th, td { text-align: left; vertical-align: top; padding: 6px 8px; border-bottom: 1px solid var(--line); }
  thead th { font-size: 11px; font-weight: 500; color: var(--text-3); border-bottom: 1px solid var(--text); white-space: nowrap; }
  table.kv th { width: 28%; font-weight: 400; color: var(--text-3); }
  tr, figure { break-inside: avoid; }
  .logo { display: inline-block; width: 16px; height: 16px; margin-right: 6px; vertical-align: -3px; border-radius: 3px; object-fit: contain; }
  .logo.ph { display: inline-flex; align-items: center; justify-content: center; background: var(--raised); color: var(--text-2); font-size: 10px; }
  .src { font-size: 11px; color: var(--text-3); }
  .mark { display: inline-block; width: 9px; height: 9px; margin-right: 6px; border-radius: 50%; vertical-align: 0; }
  .lv1 { background: var(--ok); } .lv2 { background: #86c79e; }
  .lv3 { border: 1.5px solid var(--maybe); background: linear-gradient(90deg, var(--maybe) 50%, transparent 50%); }
  .lv4 { border: 1.5px solid var(--danger); } .lvx { border: 1.5px solid var(--text-3); }
  .lvi { width: 8px; height: 8px; border-radius: 2px; background: var(--text-3); }
  .hub { display: inline-block; width: 8px; height: 8px; margin-right: 6px; border-radius: 50%; background: var(--accent); }
  .photo { float: right; width: 72px; height: 72px; margin: 0 0 8px 16px; border-radius: 8px; object-fit: cover; }
  figure.graph { margin: 0 0 8px; padding: 8px; border: 1px solid var(--line); border-radius: 8px; }
  figure svg { display: block; width: 100%; height: auto; }
  figcaption { display: flex; gap: 20px; padding: 4px 8px; font-size: 11px; color: var(--text-2); }
  .g-edge { stroke: #d4d4d8; stroke-width: 1.5; } .g-edge.pivot { stroke: var(--accent); stroke-dasharray: 5 4; }
  .g-ring { fill: none; stroke: var(--ok); stroke-width: 2.5; } .g-node.maybe .g-ring { stroke: var(--maybe); stroke-dasharray: 4 3; }
  .g-dot { fill: #fafafa; stroke: var(--line); } .g-initial { fill: var(--text-2); font-size: 18px; font-weight: 500; }
  .g-label { fill: var(--text-2); font-size: 16px; }
  .g-hub circle { fill: var(--accent); } .g-hub text { fill: var(--text); font-size: 15px; font-weight: 500; }
  .g-center circle { fill: var(--raised); stroke: var(--accent); stroke-width: 2; }
  .g-center text { fill: var(--text); font-size: 17px; font-weight: 500; }
  footer { margin-top: 32px; padding-top: 8px; border-top: 1px solid var(--line); font-size: 11px; color: var(--text-3); }
`;

// ---------- sorties : aperçu, Markdown, PDF ----------
function saveBlob(blob, name) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}
function reportFileName() {
  if ($("#report-redacted").checked) return "rapport-osint-expurge";
  const t = reportTargets()[0]?.value || "dossier";
  return `rapport-osint-${t.replace(/[^\w.@+-]/g, "_")}-${new Date().toISOString().slice(0, 10)}`;
}

async function downloadMarkdown() {
  const model = reportModel();
  if (!model.rows.length) return;
  if (model.rows.some((x) => x.history_id) || dossier.journals?.length) await attachJournals(model);
  saveBlob(new Blob([reportMarkdown(reportContent(model))], { type: "text/markdown;charset=utf-8" }), reportFileName() + ".md");
}

async function downloadReport() {
  const model = reportModel();
  if (!model.rows.length) return;
  const name = reportFileName();
  const btn = $("#report-pdf"), note = $("#report-note");
  const label = btn.textContent;
  btn.disabled = true; btn.textContent = "Préparation du PDF…"; note.hidden = true;
  let html;
  try {
    html = await buildReport(model, { includePhoto: $("#report-include-photo").checked });
    const r = await fetch("/api/report/pdf", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ html, title: model.meta.case || "Rapport OSINT", classification: model.meta.class }),
    });
    if (!r.ok) {
      let msg = `erreur ${r.status}`;
      try { const j = await r.json(); if (typeof j.detail === "string") msg = j.detail; } catch {}
      throw new Error(msg);
    }
    saveBlob(await r.blob(), name + ".pdf");
  } catch (e) {
    // repli : le même rapport en HTML, à ouvrir puis imprimer en PDF depuis le navigateur
    if (html) saveBlob(new Blob([html], { type: "text/html" }), name + ".html");
    note.textContent = html
      ? `PDF indisponible (${e.message}) : le rapport a été téléchargé en HTML, à ouvrir puis imprimer en PDF.`
      : `Rapport indisponible (${e.message}).`;
    note.hidden = false;
  } finally {
    btn.disabled = false; btn.textContent = label;
  }
}

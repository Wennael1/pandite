"use strict";
// Socle : état, détection du type, classement des résultats, fusion des doublons, petits outils.
// Scripts classiques chargés dans l'ordre (core, search, render, graph, report, main) : ils partagent la portée globale.

const $ = (s) => document.querySelector(s);
const SVG_NS = "http://www.w3.org/2000/svg";
const TYPE_LABEL = { email: "Email", username: "Pseudo", phone: "Téléphone", ip: "IP", domain: "Domaine", name: "Nom", company: "Entreprise / SIREN", image: "Image" };
const CAUSE_LABEL = {
  timeout: "délai dépassé", blocked: "bloqué par le site (anti-robot)", network: "site injoignable",
  quota: "limite de requêtes", error: "erreur du site", action_required: "action requise",
  not_configured: "non configuré", outage: "panne du site",
};

const state = {
  forcedType: "",
  query: null,
  modules: [],
  results: [],
  pivots: [],
  proposedPivots: [],
  incomplete: [],
  tab: "confirmed",
  tabChosen: false, // l'utilisateur a cliqué un onglet : on ne le change plus automatiquement
  showPossible: false,
  text: "",
  t0: 0,
  timer: null,
  done: false,
  cancelled: false,
  interrupted: false,
  abort: null,
  shown: [], // résultats dédupliqués pour l'affichage (Twitter/X fusionnés, etc.)
  history: [], // résultats locaux des dernières recherches
  activeId: "", // id de la recherche actuellement affichée
  historyId: null, // id de la recherche dans l'historique du serveur (journal d'audit, comparaison)
};

// dossier d'enquête : éléments cochés accumulés à travers TOUTES les recherches
// (pseudo, email, téléphone, domaine, nom, image) pour un rapport corrélé.
// Chaque entrée : clé -> { result, query:{value,type}, at, history_id, level?, evidence? } ; level et evidence :
// saisis par l'analyste sur l'écran Rapport (absents = valeurs par défaut). L'ordre de la Map est celui du
// rapport. Persisté dans ce navigateur.
const report = { items: new Map() };
function reportKey(r) {
  if (r.data?._group) return "id:" + r.data._group;
  return r.data?._id ? "id:" + r.data._id : r.url ? "u:" + r.url : "m:" + r.module + "|" + r.platform;
}
function saveReport() {
  try {
    const arr = [...report.items.entries()].map(([k, v]) => [k, v]);
    localStorage.setItem("pandite-report-items", JSON.stringify(arr));
    window.dispatchEvent(new Event("pandite:dossier")); // compteur du menu (shell.js)
  } catch {}
}
(function loadReport() {
  try {
    const arr = JSON.parse(localStorage.getItem("pandite-report-items") || "[]");
    for (const [k, v] of arr) if (v && v.result) report.items.set(k, v);
  } catch {}
})();

// relecture de l'analyste (serveur, par session) : clé stable du résultat -> { verdict, reason, note }
const reviews = new Map();
const resultKey = (r) => r.data?._key || null;
const reviewOf = (r) => (resultKey(r) && reviews.get(resultKey(r))) || null;
const isRejected = (r) => reviewOf(r)?.verdict === "false_positive";
const fromRejected = (item) => (item.ancestor_keys || []).some((key) => reviews.get(key)?.verdict === "false_positive");
const REJECTED_ORIGIN = "Issu d’un résultat rejeté";
async function loadReviews() {
  try {
    const r = await fetch("/api/reviews");
    if (!r.ok) return;
    reviews.clear();
    for (const [k, v] of Object.entries(await r.json())) reviews.set(k, v);
  } catch {}
}

// ---------- détection du type : demandée au serveur (une seule logique, app/core/inputs.py) ----------
let detectTimer = null;
let detectSeq = 0;
function refreshDetected() {
  clearTimeout(detectTimer);
  const seq = ++detectSeq;
  const v = $("#q").value.trim();
  const out = $("#detected");
  const error = $("#detect-error");
  if (error) error.hidden = true;
  if (state.forcedType === "image") { // pas de détection : fichier ou adresse d'image
    out.textContent = "Image"; out.title = state.imgFile ? state.imgFile.name : "";
    return;
  }
  if (!v) { out.textContent = state.forcedType ? TYPE_LABEL[state.forcedType] : "—"; out.title = ""; return; }
  out.textContent = "…";
  out.title = "";
  detectTimer = setTimeout(async () => {
    try {
      const response = await fetch("/api/detect", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ query: v, type: state.forcedType || null }),
      });
      if (!response.ok) throw new Error();
      const d = await response.json();
      if (seq !== detectSeq) return; // réponse périmée : l'utilisateur a continué à taper
      out.textContent = d.type ? TYPE_LABEL[d.type] : "?";
      out.title = d.type ? `${d.value}${d.keyword ? " + " + d.keyword : ""}` : "";
      if (error) {
        error.textContent = d.error || "";
        error.hidden = !d.error;
      }
    } catch { if (seq === detectSeq) out.textContent = "Indisponible"; }
  }, 150);
}

// ---------- classement (le serveur fournit category, status_detail et confirmation) ----------
const isConfirmed = (r) => (r.confirmation === "confirmé" ? 1 : 0);
const verdictRank = (r) => r.exists === false ? 0 : r.exists == null ? 1
  : ({ "confirmé": 4, probable: 3 }[r.confirmation] || 2);
const availabilityLabel = (r) => ({ taken: "Identifiant pris", available: "Disponible", unknown: "Disponibilité inconnue" })[r.availability];
const levelRank = (r) => ({ "confirmé": 2, probable: 1 }[r.confirmation] || 0);
const isLink = (r) => r.category === "link" || r.data?.kind === "search_link";

function bucket(r) {
  if (isLink(r)) return "links";
  if (r.status_detail === "not_applicable") return "info";
  if (r.exists === null) return r.status_detail === "action_required" ? "action" : "unknown";
  if (r.exists === false) return "notfound";
  if (isRejected(r)) return "rejected"; // écarté par l'analyste : hors compteurs, graphe et fiche
  if (r.category === "info") return "info";
  if (r.confirmation === "confirmé") return "confirmed";
  return r.confirmation === "probable" ? "probable" : "possible";
}
const STATUS_TEXT = {
  confirmed: "Confirmé", probable: "Probable", possible: "Possible", info: "Info", links: "Lien", notfound: "Non trouvé",
  action: "Action requise", unknown: "Sans réponse", rejected: "Faux positif",
};
const STATUS_CLASS = {
  confirmed: "found", probable: "probable", possible: "possible", info: "info", links: "info", notfound: "notfound",
  action: "unknown", unknown: "unknown", rejected: "notfound",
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
  if (u) return String(u).replace(/^@/, "").toLowerCase();
  if (r.availability || r.data?._origin === "email") return "";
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
  const sorted = [...rs].sort((a, b) => verdictRank(b) - verdictRank(a) || fields(b) - fields(a));
  const rep = sorted[0];
  const data = {};
  for (const r of sorted.filter((r) => r.exists === rep.exists)) for (const [k, v] of Object.entries(r.data || {})) {
    if (!k.startsWith("_") && (data[k] == null || data[k] === "")) data[k] = v;
  }
  const sourceName = (r) => r.module.split(" ·")[0].split("(")[0].trim();
  const modules = [...new Set(rs.map(sourceName))];
  const agreements = [...new Set(rs.filter((r) => r.exists && !r.availability && !r.data?._availability_only
    && sourceName(r) !== "user_scanner").map(sourceName))];
  return {
    ...rep,
    ancestor_keys: [...new Set(rs.filter((r) => r.exists === rep.exists).flatMap((r) => r.ancestor_keys || []))],
    platform: PLATFORM_NAME[dom] || rep.platform,
    module: modules.join(", "),
    data: { ...data, _id: rep.data?._id, _key: rep.data?._key, _group: rs[0].data?._id, _sources: agreements, _merged: rs.length },
  };
}
// renvoie les résultats avec les comptes en double fusionnés ; le reste intact
function dedupResults(results) {
  const groups = new Map(), others = [];
  for (const r of results) {
    if (r.category !== "account" || bucket(r) === "action") { others.push(r); continue; }
    const dom = canonDomain(r), user = usernameOf(r);
    if (!dom) { others.push(r); continue; }
    const key = user ? `${dom}|user:${user}`
      : `${dom}|site:${(PLATFORM_NAME[dom] || r.platform).toLowerCase()}`;
    (groups.get(key) || groups.set(key, []).get(key)).push(r);
  }
  const merged = [...groups].map(([key, rs]) => rs.length === 1 ? rs[0] : mergeAccounts(rs, key.split("|")[0]));
  return [...others, ...merged];
}

// durée en secondes, à la française : 4,2 s
const fmtSec = (s) => `${s.toFixed(1).replace(".", ",")} s`;
// icône « fermer » (même jeu de traits que le reste de l'interface)
const ICON_X = '<svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"><path d="M18 6 6 18M6 6l12 12"/></svg>';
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
  // logos seulement pour ce qui est trouvé : inutile de télécharger ceux des sites absents
  if (!["confirmed", "probable", "possible", "info", "links"].includes(bucket(r))) return;
  const d = domainOf(r);
  if (!d || iconState[d] === "fail") return;
  const img = new Image();
  img.alt = "";
  img.decoding = "async";
  const show = () => { av.textContent = ""; av.classList.add("has-img"); av.append(img); };
  img.onload = () => { iconState[d] = "ok"; show(); };
  img.onerror = () => { iconState[d] = "fail"; };
  termsAccepted.then(() => {
    if (!av.isConnected) return;
    img.src = iconUrl(d);
    if (iconState[d] === "ok") show(); // déjà en cache navigateur : pas de clignotement
  });
}

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text != null) e.textContent = text;
  return e;
}

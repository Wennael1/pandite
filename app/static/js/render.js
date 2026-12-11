"use strict";

// ---------- rendu ----------
// un seul rendu par image affichée : les modules qui finissent ensemble ne redessinent pas la page chacun leur tour
let renderQueued = false;
function scheduleRender() {
  if (renderQueued) return;
  renderQueued = true;
  requestAnimationFrame(() => { renderQueued = false; render(); });
}

function counts(results = state.shown) {
  const c = { confirmed: 0, probable: 0, possible: 0, info: 0, links: 0, notfound: 0, action: 0, unknown: 0, rejected: 0 };
  for (const r of results) c[bucket(r)]++;
  return c;
}

function defaultTab(c) {
  const t = state.query?.type;
  if (t === "name") return "links";
  if (["phone", "domain", "ip", "company", "aircraft"].includes(t) && c.info) return "info";
  if (c.confirmed) return "confirmed";
  if (c.probable || c.possible) return "possible";
  return state.done ? "all" : "confirmed";
}

function render() {
  $("#r-tools").href = state.query?.type ? toolsHref(state.query.type, state.query.value) : "/outils";
  state.shown = dedupResults(state.results);
  if (typeof renderInvestigationAI === "function") renderInvestigationAI();
  let reportUpdated = false;
  for (const r of state.shown) {
    const item = report.items.get(reportKey(r));
    if (item && item.history_id === state.historyId &&
        (item.result.confirmation !== r.confirmation || item.result.module !== r.module
         || item.result.evidence_url !== r.evidence_url || item.result.collected_at !== r.collected_at
         || (item.result.ancestor_keys || []).join("\n") !== (r.ancestor_keys || []).join("\n"))) {
      item.result = r;
      reportUpdated = true;
    }
  }
  if (reportUpdated) saveReport();
  const c = counts();
  if (!state.tabChosen) state.tab = defaultTab(c);
  $("#s-found").textContent = c.confirmed;
  $("#s-probable").textContent = c.probable;
  $("#s-possible").textContent = c.possible;
  $("#s-links").textContent = c.links;
  $("#s-validated").textContent = state.shown.filter((r) => reviewOf(r)?.verdict === "validated").length;
  $("#s-rejected").textContent = c.rejected;

  const finished = state.modules.filter((m) => m.status !== "running").length;
  $("#bar").max = state.modules.length || 1;
  $("#bar").value = finished;
  $("#s-progress").textContent = `Modules ${finished}/${state.modules.length}`;
  $("#module-details").hidden = !state.modules.length;
  $("#no-pivots").hidden = !!(state.pivots.length || state.proposedPivots.length);

  renderModules();
  renderNotices();
  renderPivots();
  renderProposedPivots();
  renderProfile();
  renderTabs(c);
  renderCards();
  renderGraph();
}

function renderTime() {
  const s = state.done && state.elapsedFinal != null ? state.elapsedFinal : (performance.now() - state.t0) / 1000;
  $("#s-time").textContent = fmtSec(s);
}

function renderModules() {
  const row = $("#modules-row");
  row.replaceChildren(...state.modules.map((m) => {
    const c = el("span", `mod-chip ${m.status}`, m.name);
    c.append(el("span", "t", m.status === "not_applicable" ? "non applicable" : m.elapsed != null ? fmtSec(m.elapsed) : "…"));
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
    line.append(el("span", null, `${r.platform} : ${r.error || r.data?._action_message || "action requise"}`));
    const url = r.url && (r.url.startsWith("/") ? r.url : safeUrl(r.url));
    if (url) {
      const label = r.data?._action_label || (r.data?.account === "wikimedia" ? "Renseigner le contact" : "Se connecter");
      const a = el("a", "btn primary small", label);
      a.href = url;
      line.append(a);
    }
    return line;
  }));
  const inc = $("#incomplete");
  if (state.cancelled || state.interrupted) {
    inc.hidden = false;
    $("#incomplete-text").textContent = state.cancelled
      ? "Recherche annulée. Résultats partiels affichés."
      : "Flux de recherche interrompu. Résultats partiels affichés.";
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
  box.replaceChildren(el("span", "pivots-title", "Pivots relancés"), ...state.pivots.map((p) => {
    const chip = el("span", `pivot-chip${p.strong ? "" : " guess"}${p.status === "error" ? " failed" : ""}`);
    chip.append(el("b", null, p.value));
    const n = p.counts ? ` · ${p.counts.found} trouvé${p.counts.found > 1 ? "s" : ""} / ${p.counts.total}`
      : state.done ? "" : " · en cours";
    chip.append(el("span", null, ` ${p.strong ? "" : "(supposition) "}${p.source}${n}`));
    if (fromRejected(p)) chip.append(el("span", "badge warn", REJECTED_ORIGIN));
    if (p.status === "error") chip.title = p.error || "erreur";
    return chip;
  }));
}

function renderProposedPivots() {
  const box = $("#proposed-pivots");
  box.hidden = !state.proposedPivots.length;
  box.replaceChildren(el("span", "pivots-title", "Pivots proposés"), ...state.proposedPivots.map((p) => {
    const chip = el("span", "pivot-chip guess");
    chip.append(el("b", null, p.value), el("span", null, p.source));
    if (fromRejected(p)) chip.append(el("span", "badge warn", REJECTED_ORIGIN));
    if (p.type === "id") return chip;
    const btn = el("button", "btn small", "Lancer");
    btn.type = "button";
    btn.disabled = !state.done;
    btn.setAttribute("aria-label", `Lancer la recherche de ${p.value}`);
    btn.addEventListener("click", () => search(null, p));
    chip.append(btn);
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
    if (!r.exists || levelRank(r) === 0 || r.category !== "account" || isRejected(r)) continue;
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
  const pending = !state.done && ["username", "email"].includes(state.query?.type);
  const ph = $("#p-photo");
  if (!facts.size && !accounts.length) {
    box.hidden = !pending;
    ph.replaceChildren();
    delete ph.dataset.url;
    if (pending) {
      ph.hidden = true;
      $("#p-name").textContent = state.query.value;
      $("#p-facts").replaceChildren(el("dd", "pending", "Les informations recoupées par au moins deux sources apparaîtront ici à la fin de la recherche."));
    }
    return;
  }
  box.hidden = false;
  if (ph.dataset.url !== (photo || "")) {
    ph.dataset.url = photo || "";
    ph.replaceChildren();
    if (photo) {
      const button = el("button", "btn small", "Afficher l’avatar");
      button.type = "button";
      button.addEventListener("click", () => {
        const img = new Image(64, 64);
        img.alt = "Avatar du profil";
        img.referrerPolicy = "no-referrer";
        img.addEventListener("error", () => img.replaceWith(el("span", "muted", "Avatar indisponible.")));
        img.src = safeUrl(photo);
        button.replaceWith(img);
      }, { once: true });
      ph.append(button);
    }
  }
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
  const n = { confirmed: c.confirmed, possible: c.probable + c.possible, info: c.info, links: c.links,
    failures: c.notfound + c.unknown + c.rejected, all: state.shown.length };
  for (const b of document.querySelectorAll(".tab")) {
    const f = b.dataset.filter;
    b.classList.toggle("active", f === state.tab);
    b.setAttribute("aria-selected", f === state.tab ? "true" : "false");
    b.tabIndex = f === state.tab ? 0 : -1;
    let s = b.querySelector(".c");
    if (!s) { s = el("span", "c"); b.append(s); }
    s.textContent = n[f];
  }
  $("#result-panel").setAttribute("aria-labelledby", `tab-${state.tab}`);
}

function tabForResult(r) {
  const b = bucket(r);
  if (b === "probable") return "possible";
  if (b === "notfound" || b === "unknown" || b === "rejected") return "failures";
  return b;
}

function activateTab(tab) {
  state.tab = tab;
  state.tabChosen = true;
  renderTabs(counts());
  renderCards();
}

function matchesText(r) {
  const term = state.text.trim().toLowerCase();
  if (!term) return true;
  const details = Object.fromEntries(Object.entries(r.data || {}).filter(([key]) => !key.startsWith("_")));
  const review = reviewOf(r);
  return [r.platform, r.module, r.url, r.evidence_url, r.via, r.created_at, r.confirmation_reason,
    r.error, review?.reason, review?.note, JSON.stringify(details)]
    .some((value) => value?.toLowerCase().includes(term));
}

function visibleResults() {
  const order = { action: 0, confirmed: 1, probable: 2, possible: 3, info: 4, links: 5, rejected: 6, notfound: 7 };
  return state.shown
    .filter((r) => bucket(r) !== "unknown") // les sans-réponse sont regroupés à part
    .filter((r) => state.tab === "all" || tabForResult(r) === state.tab)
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
  score_abus: "Score d’abus", signalements: "Signalements sur 90 jours", fai: "FAI", type_usage: "Type d’usage",
  tor: "Nœud Tor", pulses: "Pulses", references: "Références",
  sites_sur_cette_ip: "Sites sur cette IP", exemples_de_voisins: "Autres sites sur la même IP",
  noms_d_hote: "Noms d'hôte", domaines_lies: "Domaines liés", exemples_de_domaines_lies: "Exemples de domaines liés",
  whois: "WHOIS", scan_netlas: "Date du scan Netlas", sources: "Sources", resolved_from: "Résolu depuis",
  premiere_capture: "Première capture", derniere_capture: "Dernière capture", annees_archivees: "Années archivées",
  periodes: "Ce qu'était le site", captures: "Captures archivées", note: "À noter", count: "Nombre",
  subdomains: "Sous-domaines", subdomain_count: "Sous-domaines", total_certs: "Certificats", recent_certs: "Derniers certificats",
  date_publication: "Date de publication",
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
  non_resolus: "Non résolus", wildcard: "Wildcard DNS",
  services_tiers: "Services tiers (CNAME)", server: "Serveur", waf_cdn: "WAF / CDN",
  redirections: "Redirections", title: "Titre", robots: "robots.txt", security_txt: "security.txt", sitemap: "Sitemap",
  // email / pseudo / nom
  fingerprint: "Empreinte", created: "Créée le", uids: "Identités de la clé", revoked: "Révoquée",
  exposed_categories: "Données exposées", timeline: "Fuites par année", sectors: "Secteurs", pastes: "Pastes",
  breaches: "Fuites", entreprises: "Entreprises", naissance: "Naissance (mois/année)", score: "Score",
  criteria: "Critères", rang: "Rang", fullname: "Nom complet", bio: "Bio", location: "Localisation",
  username: "Pseudo", name: "Nom", display_name: "Nom affiché",
  // entreprise / SIREN
  denomination: "Dénomination", sigle: "Sigle", siren: "SIREN", siret: "SIRET", etat: "État",
  date_creation: "Création", forme_juridique: "Forme juridique", activite: "Activité (NAF)",
  categorie: "Catégorie", effectif: "Effectif salarié", siege: "Siège", siret_siege: "SIRET du siège",
  etablissements: "Établissements", etablissement: "Établissement saisi", tva: "TVA intracommunautaire",
  dirigeants: "Dirigeants publiés", rna: "RNA (association)", finances: "Derniers comptes publiés",
  qualites: "Qualités", lei: "LEI", immatriculation: "Immatriculation déclarée", statut_entite: "Statut de l'entité",
  statut_lei: "Statut du LEI", juridiction: "Juridiction", adresse_legale: "Adresse légale",
  premiere_immatriculation_lei: "LEI attribué le", mise_a_jour: "Mise à jour", renouvellement: "Renouvellement",
  societe_mere_ultime: "Société mère ultime", filiales_directes: "Filiales directes déclarées",
  exemples_de_filiales: "Exemples de filiales", avis: "Avis publiés", derniers_avis: "Derniers avis",
  marches: "Marchés déclarés", derniers_marches: "Derniers marchés", periode: "Période couverte",
  annonces: "Annonces", dernieres_annonces: "Dernières annonces", sites_declares: "Sites déclarés",
};

function renderData(dl, data) {
  for (const [k, v] of Object.entries(data || {})) {
    if (k.startsWith("_")) continue; // champs internes (identifiant de résultat…)
    if (v == null || v === "" || (Array.isArray(v) && !v.length)) continue;
    dl.append(el("dt", null, FIELD_LABEL[k] || k));
    const dd = el("dd", /^(username|e164|domain|ip|handle|fingerprint|sha256|id)$/.test(k) ? "identifier" : "");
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

// cartes gardées d'un rendu à l'autre (clé -> nœud) : pas de reconstruction, pas de logos rechargés
const cardCache = new Map();
function cardSignature(r) {
  return [bucket(r), r.platform, r.module, r.url, r.confirmation, r.confirmation_reason, r.via, r.error, r.availability, r.evidence_url, r.collected_at, r.created_at,
    r.data?._sources?.join(", "), Object.keys(r.data || {}).length, JSON.stringify(reviewOf(r)), fromRejected(r),
    capturesOf(r).length].join("");
}

function buildCard(r) {
  const tpl = $("#card-tpl");
  const node = tpl.content.firstElementChild.cloneNode(true);
  const b = bucket(r);
  node.id = cardId(r);
  fillAvatar(node.querySelector(".avatar"), r);
  node.querySelector(".platform").textContent = r.platform;
  node.querySelector(".module").textContent = r.module;
  const sources = r.data?._sources || [];
  if (sources.length > 1) node.querySelector(".sources").textContent = `Modules · ${sources.join(", ")}`;
  const status = node.querySelector(".status");
  status.textContent = r.status_detail === "not_applicable" ? "Non applicable" : STATUS_TEXT[b];
  status.classList.add(STATUS_CLASS[b]);
  const url = r.url && safeUrl(r.url);
  const evidence = r.evidence_url && safeUrl(r.evidence_url);
  if (url && url !== evidence) {
    const link = node.querySelector(".link");
    link.href = url;
    link.textContent = url;
  }
  if (evidence) {
    const source = node.querySelector(".evidence-url");
    source.href = evidence;
    source.textContent = evidence;
    node.querySelector(".evidence").hidden = false;
  }
  const time = node.querySelector(".collected-at");
  if (r.collected_at) {
    time.dateTime = r.collected_at;
    time.textContent = `Collecté le ${new Date(r.collected_at).toLocaleString("fr-FR")}`;
    time.title = r.collected_at;
  }
  node.querySelector(".created-at").textContent = r.created_at ? `Créé vers ${fmtDay(r.created_at)}` : "";
  renderData(node.querySelector(".data"), r.data);
  node.querySelector(".err").textContent = r.error || "";
  const action = node.querySelector(".login-btn");
  const actionUrl = r.url?.startsWith("/comptes") ? r.url : url;
  action.hidden = b !== "action" || !actionUrl;
  if (!action.hidden) {
    action.href = actionUrl;
    if (r.data?._action_label) action.textContent = r.data._action_label;
  }
  const via = node.querySelector(".via");
  via.textContent = r.via ? `via ${r.via}` : "";
  if (fromRejected(r)) via.prepend(el("span", "badge warn", REJECTED_ORIGIN), " ");
  const cf = node.querySelector(".confirm");
  cf.textContent = [availabilityLabel(r), r.confirmation_reason].filter(Boolean).join(" · ");
  cf.classList.toggle("ok", isConfirmed(r) === 1);
  cf.classList.toggle("probable", r.confirmation === "probable");
  const rv = reviewOf(r), rvBox = node.querySelector(".review");
  if (rv) {
    rvBox.hidden = false;
    rvBox.classList.toggle("validated", rv.verdict === "validated");
    rvBox.classList.toggle("rejected", rv.verdict === "false_positive");
    const label = { validated: "Validé", false_positive: "Faux positif" }[rv.verdict];
    rvBox.replaceChildren(...[label && el("b", null, label), label && rv.reason && el("span", null, ` · ${rv.reason}`),
      rv.note && el("div", "review-note", `Note : ${rv.note}`)].filter(Boolean));
  }
  fillCaptures(node, r);
  const reviewBtn = node.querySelector(".review-btn");
  reviewBtn.hidden = !resultKey(r) || isLink(r) || r.exists === null;
  reviewBtn.addEventListener("click", () => openReview(node._result));
  const pick = node.querySelector(".pick");
  pick.addEventListener("click", () => {
    if (!report.id) {
      fail("Choisissez un dossier actif dans Rapport.");
      return;
    }
    const key = reportKey(node._result);
    if (report.items.has(key)) report.items.delete(key);
    else addToReport(node._result);
    updateCardPick(node);
    updateReportBtn();
    saveReport();
  });
  if (!state.done) {  // arrivée en direct : un court fondu, une seule fois
    node.classList.add("enter");
    node.addEventListener("animationend", () => node.classList.remove("enter"), { once: true });
  }
  return node;
}

function updateCardPick(node) {
  const selected = report.items.has(reportKey(node._result));
  const pick = node.querySelector(".pick");
  pick.textContent = selected ? "✓ Rapport" : "+ Rapport";
  pick.setAttribute("aria-label", `Rapport — ${node._result.platform}`);
  pick.setAttribute("aria-pressed", String(selected));
  node.classList.toggle("picked", selected);
}

function renderCards() {
  const list = visibleResults();
  const box = $("#cards");
  const used = new Set();
  const nodes = list.map((r) => {
    const key = cardId(r), sig = cardSignature(r);
    let node = cardCache.get(key);
    if (!node || node._sig !== sig || used.has(node)) {
      node = buildCard(r);
      node._sig = sig;
      if (!used.has(cardCache.get(key))) cardCache.set(key, node);
    }
    used.add(node);
    node._result = r;
    updateCardPick(node);
    return node;
  });
  if (nodes.length && !nodes.some((node) => node.tabIndex === 0)) nodes[0].tabIndex = 0;
  for (const node of cardCache.values()) if (!used.has(node)) node.tabIndex = -1;
  // ne déplace que ce qui a changé de place
  nodes.forEach((n, i) => { if (box.children[i] !== n) box.insertBefore(n, box.children[i] || null); });
  while (box.children.length > nodes.length) box.lastElementChild.remove();
  renderUnknownGroups();

  const empty = $("#empty");
  empty.hidden = list.length > 0 || !$("#unknown-groups").hidden;
  if (!list.length) {
    const left = state.modules.filter((m) => m.status === "running").length;
    empty.textContent = !state.done ? `Recherche en cours… ${left} module${left > 1 ? "s" : ""} encore en attente.`
      : state.text ? "Aucun résultat pour ce filtre." : "Aucun résultat dans cette catégorie.";
  }
}

function openCardDetails(result) {
  const dialog = el("dialog", "card-detail");
  dialog.setAttribute("aria-label", `Fiche · ${result.platform}`);
  const close = el("button", "btn small", "Fermer");
  close.type = "button";
  close.addEventListener("click", () => dialog.close());
  const head = el("div", "dialog-head");
  head.append(el("h2", null, result.platform), close);
  const data = el("dl", "data");
  renderData(data, result.data);
  dialog.append(head, el("p", "muted", result.module));
  for (const url of new Set([safeUrl(result.url), safeUrl(result.evidence_url)].filter(Boolean))) {
    const source = el("p");
    source.append(valueNode(url));
    dialog.append(source);
  }
  if (result.created_at) dialog.append(el("p", "muted", `Date de création · ${result.created_at}`));
  if (result.collected_at) dialog.append(el("p", "muted", `Date de collecte · ${result.collected_at}`));
  const review = reviewOf(result);
  if (review?.note) dialog.append(el("p", null, `Note de relecture · ${review.note}`));
  if (result.error) dialog.append(el("p", null, result.error));
  if (data.childElementCount) dialog.append(data);
  dialog.addEventListener("close", () => dialog.remove(), { once: true });
  document.body.append(dialog);
  dialog.showModal();
  close.focus();
}

function enableCardNavigation(container, selector) {
  container.addEventListener("focusin", (event) => {
    if (!event.target.matches(selector)) return;
    for (const card of container.querySelectorAll(selector)) card.tabIndex = card === event.target ? 0 : -1;
  });
  container.addEventListener("keydown", (event) => {
    if (event.altKey || event.ctrlKey || event.metaKey || event.shiftKey || !event.target.matches(selector)) return;
    const direction = { j: 1, ArrowDown: 1, ArrowRight: 1, k: -1, ArrowUp: -1, ArrowLeft: -1 }[event.key];
    if (event.key === "Enter") {
      event.preventDefault();
      openCardDetails(event.target._result);
    } else if (direction) {
      event.preventDefault();
      const neighbor = direction > 0 ? event.target.nextElementSibling : event.target.previousElementSibling;
      if (neighbor?.matches(selector)) neighbor.focus();
    }
  });
}

// Sans réponse regroupés par module et par cause dans « Échecs » et « Tous ».
function renderUnknownGroups() {
  const box = $("#unknown-groups");
  const unknown = state.shown.filter((r) => bucket(r) === "unknown" && matchesText(r));
  box.hidden = !["all", "failures"].includes(state.tab) || !unknown.length;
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

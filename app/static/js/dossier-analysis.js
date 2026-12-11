"use strict";

const DOSSIER_EVENT_TYPES = {
  account: "Compte", certificate: "Certificat", breach: "Fuite", archive: "Archive",
  registry: "Registre", publication: "Publication", note: "Note", collection: "Collecte",
};

function dossierDate(value) {
  // Les horodatages numériques ne sont convertis que par les appelants qui connaissent l'unité.
  if (typeof value !== "string") return null;
  const match = /^(\d{4})(?:-(\d{2})(?:-(\d{2})(?:[T ](?:[01]\d|2[0-3]):[0-5]\d(?::[0-5]\d(?:\.\d+)?)?(?:Z|[+-](?:[01]\d|2[0-3]):?[0-5]\d)?)?)?)?$/.exec(value.trim());
  if (!match) return null;
  const [, year, month, day] = match;
  if (year === "0000" || (month && (+month < 1 || +month > 12))) return null;
  const date = [year, month, day].filter(Boolean).join("-");
  if (day) {
    const parsed = new Date(date);
    if (!Number.isFinite(+parsed) || parsed.toISOString().slice(0, 10) !== date) return null;
  }
  return { date, precision: day ? "jour" : month ? "mois" : "année" };
}

function dossierUnixDate(value) {
  if (typeof value !== "number" || !Number.isFinite(value)) return null;
  const parsed = new Date(value * 1000);
  return Number.isFinite(+parsed) ? parsed.toISOString().slice(0, 10) : null;
}

function dossierArchiveDate(url) {
  const match = /^https?:\/\/web\.archive\.org\/web\/(\d{4})(\d{2})(\d{2})(?:\d{6})?(?:[a-z]+_)?\//i.exec(url || "");
  return match ? match.slice(1).join("-") : null;
}

function dossierTargetKey(query) {
  return query?.value ? JSON.stringify([query.type || "", query.value]) : "";
}

function dossierResultEntries(items, snapshots) {
  const entryId = (id, result) => JSON.stringify([String(id || ""), reportKey(result)]);
  const saved = new Map(items.map((item, index) => [
    entryId(item.history_id, item.result), { ...item, row: index, href: `#dossier-element-${index + 1}` },
  ]));
  const entries = [...saved.values()];
  for (const snapshot of snapshots) {
    for (const result of snapshot.results) {
      const id = entryId(snapshot.history_id, result);
      const item = saved.get(id);
      if (item) {
        item.result = { ...result, ...item.result, data: { ...result.data, ...item.result.data } };
        continue;
      }
      const hash = new URLSearchParams({ ouvrir: snapshot.history_id, fiche: cardId(result) });
      entries.push({ result, query: snapshot.query, history_id: snapshot.history_id, href: `/#${hash}` });
    }
  }
  return entries;
}

function dossierTimeline(entries, notes, snapshots = []) {
  const events = new Map();
  const notedReviews = new Set();
  const knownBreaches = new Set();
  for (const { result: r, query } of entries) {
    if (r.data?.breach_only && dossierDate(String(r.data.breach_year ?? ""))) {
      knownBreaches.add(JSON.stringify([dossierTargetKey(query), r.platform, String(r.data.breach_year)]));
    }
  }
  for (const entry of entries) {
    const { result: r, query, href, row } = entry;
    const d = r.data || {};
    const source = r.module.split(" · ")[0];
    const review = reviewOf(r);
    const confidence = entryLevel(entry);
    const url = safeUrl(r.evidence_url) || safeUrl(r.url);
    const add = (value, type, label, details = {}) => {
      const date = dossierDate(value);
      if (!date) return;
      const event = { ...date, type, label, source, confidence, query, href, url, row, ...details };
      const key = JSON.stringify([event.date, event.type, event.label, event.source, href, event.url]);
      events.set(key, event);
    };

    add(r.collected_at || entry.at, "collection", `Collecte · ${r.platform}`);
    if (r.category === "account") {
      const created = [d.created_exact, r.created_at, d.created_at, d.createdAt, d.created, d.date_joined]
        .map(dossierDate).filter(Boolean).sort((a, b) => b.date.length - a.date.length)[0];
      add(created?.date, "account", `Création du compte · ${r.platform}`);
    }
    for (const handle of Array.isArray(d.handle_history) ? d.handle_history : []) {
      if (handle?.handle) {
        add(handle.since, "account", `Pseudo enregistré · ${handle.handle}`, { source: "Bluesky · journal PLC" });
      }
    }

    if (source === "crtsh") {
      for (const cert of Array.isArray(d.recent_certs) ? d.recent_certs : []) {
        if (typeof cert !== "string") continue;
        const match = /^(.*?) → (.*?) · (.+)$/.exec(cert);
        if (!match) continue;
        add(match[1], "certificate", `Début de validité · ${match[3]}`);
        add(match[2], "certificate", `Fin de validité · ${match[3]}`);
      }
    }
    if (source === "xposedornot") {
      const breachConfidence = confidence === "Info" ? "3 — Possiblement vraie" : confidence;
      add(String(d.breach_year ?? ""), "breach", `Fuite · ${r.platform}`, { confidence: breachConfidence });
      for (const breach of Array.isArray(d.breaches) ? d.breaches : []) {
        const match = typeof breach === "string" && /^(.*) \((\d{4})\)$/.exec(breach);
        if (match && !knownBreaches.has(JSON.stringify([dossierTargetKey(query), match[1], match[2]]))) {
          add(match[2], "breach", `Fuite · ${match[1]}`, { confidence: breachConfidence });
        }
      }
    }

    const captures = new Map();
    const archivedUrls = [d.snapshot_url, ...(Array.isArray(d.captures) ? d.captures : [])];
    for (const candidate of archivedUrls) {
      const date = dossierArchiveDate(candidate);
      if (date) {
        captures.set(date, true);
        add(date, "archive", `Capture Wayback · ${r.platform}`, { url: safeUrl(candidate) });
      }
    }
    const seen = typeof d.first_seen === "string" && /^(\d{2})\/(\d{2})\/(\d{4})$/.exec(d.first_seen);
    for (const value of [d.premiere_capture, d.derniere_capture,
      source === "wayback" ? (seen ? `${seen[3]}-${seen[2]}-${seen[1]}` : d.first_seen) : null]) {
      if (value && !captures.has(value)) add(value, "archive", `Capture Wayback · ${r.platform}`);
    }
    for (const capture of capturesOf(r)) {
      add(capture.captured_at, "collection", `Capture de preuve · ${r.platform}`, { source: "Enquêteur" });
    }
    for (const [field, label] of Object.entries({
      creation: "Enregistrement", modification: "Modification", expiration: "Expiration",
    })) {
      if (source === "rdap" || source === "whois") add(d[field], "registry", `${label} · ${r.platform}`);
    }

    const publication = [d.date_publication, d.publishedDate, d.published_at, d.publication, d["date de publication"],
      source === "searxng_dorks" ? d.date : null].find((value) => dossierDate(value));
    add(publication, "publication", `Publication · ${r.platform}`);
    // Les notes historiques sans horodatage restent dans la fiche.
    const reviewKey = resultKey(r);
    if (review?.note && !notedReviews.has(reviewKey)) {
      notedReviews.add(reviewKey);
      add(dossierUnixDate(review.updated_at), "note", `Note de relecture · ${r.platform}`, { source: "Enquêteur" });
    }
  }

  for (const snapshot of snapshots) {
    const date = dossierDate(dossierUnixDate(snapshot.started_at));
    if (!date) continue;
    const href = `/#${new URLSearchParams({ ouvrir: snapshot.history_id })}`;
    events.set(href, { ...date, type: "collection", label: "Début de la recherche", source: "PANDITE",
      confidence: "Info", query: snapshot.query, href });
  }
  const date = dossierDate(dossierUnixDate(notes.updatedAt));
  if (notes.text?.trim() && date) {
    events.set("notes", { ...date, type: "note", label: "Mise à jour des notes du dossier",
      source: "Enquêteur", confidence: "Info", href: "#rm-notes" });
  }
  return [...events.values()];
}

function filterDossierTimeline(events, { target = "", source = "", type = "", order = "desc" } = {}) {
  const direction = order === "asc" ? 1 : -1;
  return events.filter((event) => (!target || dossierTargetKey(event.query) === target)
    && (!source || event.source === source) && (!type || event.type === type))
    .sort((a, b) => direction * a.date.localeCompare(b.date) || a.label.localeCompare(b.label, "fr"));
}

function dossierTimelineCsv(events) {
  const rows = [["Date", "Précision", "Événement", "Cible", "Source", "Type", "Confiance", "Lien"]];
  rows.push(...events.map((event) => [event.date, event.precision, event.label, event.query?.value, event.source,
    DOSSIER_EVENT_TYPES[event.type], event.confidence, safeUrl(event.url) || event.href || ""]));
  // Empêche les tableurs d'interpréter les champs libres comme des formules.
  const cell = (value) => {
    const text = String(value ?? "");
    const literal = /^[\t\r\n]|^\s*[=+@-]/.test(text) ? "'" + text : text;
    return '"' + literal.replaceAll('"', '""') + '"';
  };
  return "\ufeff" + rows.map((row) => row.map(cell).join(",")).join("\r\n") + "\r\n";
}

function dossierGraph(entries) {
  const signals = new Map();
  const record = (kind, value, entry) => {
    if (!value) return;
    const key = JSON.stringify([kind, value]);
    if (!signals.has(key)) signals.set(key, { kind, value, targets: new Map() });
    const targets = signals.get(key).targets;
    const target = dossierTargetKey(entry.query);
    if (!targets.has(target)) targets.set(target, new Map());
    targets.get(target).set(entry.href, entry);
  };
  const host = (value) => typeof value === "string" && /^[\w.-]+\.[a-z0-9-]+\.?$/i.test(value)
    ? value.toLowerCase().replace(/^www\.|\.$/g, "") : "";
  const identifier = (value) => typeof value === "string" ? value.trim().toLowerCase().replace(/^@/, "") : "";
  const signalType = { username: "Pseudo", domain: "Domaine", email: "Adresse e-mail", name: "Nom",
    phone: "Téléphone", ip: "Adresse IP" };
  const profile = (value) => {
    const url = safeUrl(value);
    if (!url) return "";
    const u = new URL(url);
    if (u.username || u.password || u.pathname === "/") return "";
    return u.hostname.replace(/^www\./, "") + u.pathname.replace(/\/$/, "") + u.search;
  };
  for (const entry of entries) {
    const { query, result: r } = entry;
    if (!query?.value || r.exists !== true || r.data?.breach_only || isLink(r) || isRejected(r)) continue;
    const d = r.data || {};
    const items = (value) => Array.isArray(value) ? value : [];
    const pivot = (type, value) => record(signalType[type] || "Pivot",
      type === "domain" ? host(value) : identifier(value), entry);

    if (signalType[query.type]) pivot(query.type, query.value);
    if (query.type === "email") record("Domaine", host(query.value.split("@").at(-1)), entry);
    record("Domaine", host(d.domain), entry);
    const website = safeUrl(d.website);
    if (website) record("Domaine", host(new URL(website).hostname), entry);
    for (const value of [d.username, d.site_username, d.handle]) record("Pseudo", identifier(value), entry);
    for (const p of items(r.pivots)) if (p?.value) pivot(p.type, p.value);
    if (r.via) {
      const via = parseVia(r.via);
      const type = { pseudo: "username", domaine: "domain", email: "email", "e-mail": "email",
        nom: "name", IP: "ip", téléphone: "phone" }[via.kind];
      if (via.kind) pivot(type, via.value);
    }
    for (const value of [d.profile_url, d.profileUrl, d.html_url, d.website,
      r.category === "account" ? r.url : null, ...items(d.links)]) record("Profil lié", profile(value), entry);
    for (const account of items(d.accounts)) {
      const value = typeof account === "string" && account.match(/https?:\/\/[^\s]+/)?.[0];
      if (value) record("Profil lié", profile(value), entry);
    }
    for (const hash of [d.gravatar_hash, r.module === "gravatar" ? d.md5 : null]) {
      if (typeof hash === "string" && /^(?:[a-f\d]{32}|[a-f\d]{64})$/i.test(hash)) {
        record("Empreinte Gravatar", hash.toLowerCase(), entry);
      }
    }
    if (!d.avatar_is_default) {
      if (typeof d._avatar_sha256 === "string" && /^[a-f\d]{64}$/i.test(d._avatar_sha256)) {
        record("Avatar identique (SHA-256)", d._avatar_sha256.toLowerCase(), entry);
      }
      const avatar = safeUrl(d.avatar || d.avatar_url || d.image);
      if (avatar) {
        const u = new URL(avatar);
        const hash = /^(?:www\.|secure\.)?gravatar\.com$/.test(u.hostname)
          && /^\/avatar\/([a-f\d]{32}|[a-f\d]{64})$/i.exec(u.pathname);
        if (hash) record("Empreinte Gravatar", hash[1].toLowerCase(), entry);
        else if (!u.username && !u.password && !/default|placeholder|identicon|initials|\/embed\/avatars\//i.test(u.pathname)) {
          u.hash = "";
          record("Avatar", u.href, entry);
        }
      }
    }
  }
  return [...signals.values()].filter((signal) => signal.targets.size > 1)
    .sort((a, b) => b.targets.size - a.targets.size || a.kind.localeCompare(b.kind, "fr")
      || a.value.localeCompare(b.value, "fr"));
}

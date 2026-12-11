"use strict";
// Écran Modules (/modules) : modules par type d'entrée, description, actif ou non par défaut,
// santé sur 7 jours (/api/health/sites) et compte ou clé dont le module se sert (lien vers Mes comptes).

const MODULE_TYPES = ["email", "username", "phone", "domain", "ip", "name", "company", "aircraft", "image"];
const TYPE_ANCHOR = { email: "email", username: "pseudo", phone: "telephone", domain: "domaine", ip: "ip",
  name: "nom", company: "entreprise", aircraft: "aeronef", image: "image" };
const mods = { list: [], health: {} };

// santé des sources sur 7 jours, agrégée par module
async function moduleHealth() {
  try {
    const response = await fetch("/api/health/sites");
    if (!response.ok) return null;
    const { sites } = await response.json();
    const by = {};
    for (const s of sites) {
      const h = (by[s.module] ||= { total: 0, success: 0, unknown: 0, error: 0, lat: 0 });
      h.total += s.total; h.success += s.success; h.unknown += s.unknown; h.error += s.error;
      h.lat += (s.avg_latency_ms || 0) * s.total;
    }
    return by;
  } catch { return null; }
}

const pct = (n, total) => `${Math.round((100 * n) / total)} %`;

function healthNode(h) {
  const box = el("div", "mod-health");
  if (!h?.total) {
    box.append(el("span", "muted", "Aucune mesure sur 7 jours"));
    return box;
  }
  const rate = Math.round((100 * h.success) / h.total);
  const level = rate >= 80 ? "ok" : rate >= 50 ? "warn" : "bad";
  const dl = el("dl", "mod-health-figures");
  for (const [label, value, cls] of [
    ["Réponses nettes", pct(h.success, h.total), `rate ${level}`],
    ["Inconnus", pct(h.unknown, h.total), ""],
    ["Erreurs", pct(h.error, h.total), h.error ? "bad" : ""],
    ["Latence", `${Math.round(h.lat / h.total)} ms`, ""],
  ]) {
    const div = el("div", cls);
    div.append(el("dt", null, label), el("dd", null, value));
    dl.append(div);
  }
  const meter = el("meter");
  meter.min = 0; meter.max = 100; meter.low = 50; meter.high = 80; meter.optimum = 100; meter.value = rate;
  meter.setAttribute("aria-label", `Réponses nettes : ${rate} %`);
  box.append(meter, dl, el("span", "muted small-print", `sur ${h.total} réponse${h.total > 1 ? "s" : ""}`));
  return box;
}

function moduleNode(m) {
  const li = el("li", "mod-card" + (m.enabled ? "" : " off"));
  const head = el("div", "mod-head");
  head.append(el("h3", "mono", m.name));
  head.append(el("span", `badge ${m.enabled ? "ok" : ""}`, m.enabled ? "Actif" : "Désactivé par défaut"));
  li.append(head, el("p", "mod-desc", m.description || "—"));
  if (m.account) {
    const p = el("p", "mod-account");
    const contact = m.account.name === "wikimedia";
    const google = m.account.name === "google";
    const label = contact ? "Contact requis" : google ? "Compte requis" : m.account.required ? "Clé requise" : "Clé facultative";
    p.append(el("span", `badge ${m.account.required ? "warn" : ""}`, label), " ");
    const a = el("a", null, m.account.label);
    a.href = "/comptes#" + m.account.name;
    p.append(a);
    if (!contact) p.append(el("span", "muted", m.account.required ? " : nécessaire pour interroger ce service."
      : " : le module marche sans, avec une limite plus basse."));
    li.append(p);
  }
  if (mods.health) li.append(healthNode(mods.health[m.name]));
  return li;
}

function renderModules() {
  const text = $("#modules-filter").value.trim().toLowerCase();
  const match = (m) => !text || `${m.name} ${m.description || ""}`.toLowerCase().includes(text);
  const groups = [];
  const anchors = [];
  const shownNames = new Set(); // un module peut accepter plusieurs types : compté une fois
  for (const t of MODULE_TYPES) {
    const all = mods.list.filter((m) => m.inputs.includes(t));
    const list = all.filter(match);
    if (!list.length) continue;
    list.forEach((m) => shownNames.add(m.name));
    const sec = el("section", "panel screen-panel mod-group");
    sec.id = TYPE_ANCHOR[t];
    sec.setAttribute("aria-labelledby", `mods-${t}`);
    const h2 = el("h2", null, TYPE_LABEL[t]);
    h2.id = `mods-${t}`;
    h2.append(" ", el("span", "n", `${all.filter((m) => m.enabled).length} actifs sur ${all.length}`));
    const ul = el("ul", "mod-list");
    // actifs d'abord, puis par nom
    ul.append(...list.sort((a, b) => b.enabled - a.enabled || a.name.localeCompare(b.name)).map(moduleNode));
    sec.append(h2, ul);
    groups.push(sec);
    const a = el("a", "btn small", `${TYPE_LABEL[t]} (${list.length})`);
    a.href = `#${TYPE_ANCHOR[t]}`;
    anchors.push(a);
  }
  $("#health-message").hidden = mods.health !== null;
  $("#modules-groups").replaceChildren(...groups);
  $("#modules-anchors").replaceChildren(...anchors);
  const status = $("#modules-status");
  const shown = shownNames.size;
  status.textContent = shown ? `${shown} module${shown > 1 ? "s" : ""} affiché${shown > 1 ? "s" : ""}.`
    : text ? "Aucun module ne correspond au filtre." : "Aucun module.";
}

(async () => {
  try {
    const [list, health] = await Promise.all([fetch("/api/modules").then((r) => {
      if (!r.ok) throw new Error(`erreur ${r.status}`);
      return r.json();
    }), moduleHealth()]);
    mods.list = list;
    mods.health = health;
  } catch (e) {
    $("#modules-status").textContent = `Liste des modules indisponible : ${e.message}.`;
    return;
  }
  renderModules();
  if (location.hash) document.getElementById(location.hash.slice(1))?.scrollIntoView();
})();
$("#health-retry").addEventListener("click", async (event) => {
  const button = event.currentTarget;
  button.disabled = true;
  mods.health = await moduleHealth();
  renderModules();
  if (mods.health) $("#modules-filter").focus();
  button.disabled = false;
});
$("#modules-filter").addEventListener("input", renderModules);

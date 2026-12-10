// Personas v2 : génération d'identité cohérente, fiches réutilisables, assistant de mise en place.
// Aucune création de compte ni de boîte mail : Pandite prépare, l'utilisateur crée à la main.
const $ = (s, root = document) => root.querySelector(s);
const el = (tag, cls, text) => {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
};
const status = $("#persona-status");
const say = (msg) => { status.textContent = msg; };

async function api(path, options = {}) {
  const r = await fetch(`/api/personas${path}`, {
    headers: options.body ? { "Content-Type": "application/json" } : {}, ...options,
    body: options.body ? JSON.stringify(options.body) : undefined,
  });
  if (r.status === 403) { $("#persona-terms").hidden = false; throw new Error("Accord sur les conditions requis."); }
  if (!r.ok) {
    let detail = `Erreur ${r.status}`;
    try { const j = await r.json(); detail = typeof j.detail === "string" ? j.detail : "Champ invalide : vérifiez la fiche."; } catch {}
    throw new Error(detail);
  }
  return r.status === 204 ? null : r.json();
}

// champs de l'identité : [clé, libellé, type] ; list = une valeur par ligne
const FIELDS = [
  ["first_name", "Prénom"], ["last_name", "Nom"], ["gender", "Genre", "gender"], ["birth_date", "Naissance", "date"],
  ["city", "Ville"], ["job", "Métier"], ["studies", "Études"], ["background", "Parcours", "area"],
  ["interests", "Centres d’intérêt", "list"], ["bio", "Bio", "area"], ["usernames", "Pseudos", "list"],
  ["email_suggestions", "Adresses à créer (suggestions)", "list"], ["password", "Mot de passe suggéré", "secret"],
];
// champs dont dépendent les autres : on les garde quand on régénère un seul champ
const ANCHORS = ["gender", "first_name", "last_name", "birth_date", "city", "job", "studies", "interests"];

function fieldInput(key, kind, value) {
  if (kind === "gender") {
    const s = el("select", "field");
    for (const [v, t] of [["f", "Femme"], ["m", "Homme"]]) { const o = el("option", null, t); o.value = v; s.append(o); }
    s.value = value; return s;
  }
  if (kind === "area" || kind === "list") {
    const t = el("textarea", "field"); t.rows = kind === "list" ? 4 : 3;
    t.value = kind === "list" ? (value || []).join("\n") : value || ""; return t;
  }
  const i = el("input", "field");
  i.type = kind === "date" ? "date" : "text";
  if (kind === "secret") i.classList.add("mono");
  i.value = value || ""; return i;
}

// formulaire d'identité modifiable, avec « ↻ » par champ (régénère ce champ en gardant les autres)
function profileForm(box, profile) {
  box.replaceChildren();
  const meta = el("p", "muted", `${profile.country_label} · langue ${profile.language} · fuseau ${profile.timezone}${profile.age ? ` · ${profile.age} ans` : ""}`);
  box.append(meta);
  const inputs = {};
  const error = el("p", "error");
  error.setAttribute("role", "alert");
  error.hidden = true;
  for (const [key, label, kind] of FIELDS) {
    const row = el("label", "persona-field");
    row.append(el("span", null, label));
    const input = fieldInput(key, kind, profile[key]);
    input.name = key; inputs[key] = input;
    const regen = el("button", "btn icon", "↻");
    regen.type = "button"; regen.title = `Régénérer : ${label}`; regen.setAttribute("aria-label", `Régénérer ${label}`);
    regen.addEventListener("click", async () => {
      error.hidden = true;
      row.after(error);
      regen.disabled = true;
      try {
        const current = read();
        const keep = {};
        for (const k of ANCHORS) if (k !== key && current[k] !== undefined) keep[k] = current[k];
        // les textes dérivés suivent leur source : changer le prénom refait pseudos et adresses
        const fresh = await api("/generate", { method: "POST", body: { country: profile.country, keep } });
        const next = { ...current };
        next[key] = fresh[key];
        if (["first_name", "last_name", "birth_date", "gender"].includes(key)) {
          Object.assign(next, { usernames: fresh.usernames, email_suggestions: fresh.email_suggestions, background: fresh.background });
          if (key === "gender") Object.assign(next, { first_name: fresh.first_name, job: fresh.job });
        }
        if (["city", "job", "studies", "interests"].includes(key)) Object.assign(next, { background: fresh.background, bio: fresh.bio });
        profileForm(box, { ...profile, ...next, age: fresh.age });
        box.querySelector(`[name="${key}"] + button`)?.focus();
      } catch (e) {
        error.textContent = `Régénération impossible. ${e.message}`;
        error.hidden = false;
      } finally {
        regen.disabled = false;
      }
    });
    row.append(input, regen);
    box.append(row);
  }
  const read = () => {
    const out = { ...profile };
    for (const [key, , kind] of FIELDS) {
      const v = inputs[key].value;
      out[key] = kind === "list" ? v.split("\n").map((x) => x.trim()).filter(Boolean) : v.trim();
    }
    return out;
  };
  box.read = read;
}

// ---------- génération ----------
async function initGenerator() {
  const countries = await api("/countries");
  for (const c of countries) { const o = el("option", null, c.label); o.value = c.code; $("#gen-country").append(o); }
  $("#gen-go").addEventListener("click", async () => {
    try {
      const p = await api("/generate", { method: "POST", body: { country: $("#gen-country").value } });
      profileForm($("#gen-fields"), p);
      $("#gen-result").hidden = false; say("");
    } catch (e) { say(e.message); }
  });
  $("#gen-save").addEventListener("click", async () => {
    try {
      const saved = await api("", { method: "POST", body: { profile: $("#gen-fields").read() } });
      $("#gen-result").hidden = true;
      say(`Persona « ${saved.profile.first_name} ${saved.profile.last_name} » enregistré.`);
      await refresh(); openDetail(saved.id);
    } catch (e) { say(e.message); }
  });
}

// ---------- liste ----------
let personas = [];
async function refresh() {
  personas = await api("");
  const list = $("#persona-list");
  list.replaceChildren();
  $("#persona-empty").hidden = personas.length > 0;
  for (const p of personas) {
    const b = el("button", "persona-item");
    b.type = "button";
    const done = CHECKLIST.filter(([k]) => p.checklist?.[k]).length;
    b.append(el("b", null, `${p.profile.first_name} ${p.profile.last_name}`),
      el("span", "mono", p.profile.usernames?.[0] || ""),
      el("span", "muted", `${p.status} · ${p.accounts.length} compte(s) · ${p.investigations.length} enquête(s) · préparation ${done}/${CHECKLIST.length}`));
    if (p.review_due) b.append(el("span", "warn", "Revue à faire"));
    b.addEventListener("click", () => openDetail(p.id));
    list.append(b);
  }
}

// ---------- assistant « Monter un sock puppet » ----------
const CHECKLIST = [
  ["vm", "Machine virtuelle dédiée", "Une VM par persona (ou au minimum par famille de personas), instantané propre avant la première connexion."],
  ["browser", "Profil de navigateur dédié", "Aucune extension ni synchronisation liée à vos comptes ; mots de passe hors du navigateur."],
  ["network", "Réseau cohérent", "Sortie réseau (VPN ou autre) dans le pays du persona, jamais votre IP personnelle ou professionnelle."],
  ["locale", "Fuseau et langue", "Fuseau horaire et langue du système et du navigateur alignés sur la fiche (voir en haut de la fiche)."],
  ["identity", "Identité relue", "Prénom, âge, ville, métier, parcours et centres d’intérêt cohérents entre eux ; aucun élément de votre vie réelle."],
  ["mailbox", "Boîte mail créée à la main", "Créez vous-même l’adresse chez un fournisseur suggéré, depuis la VM, puis notez-la dans « Adresse créée »."],
  ["phone", "Numéro de téléphone légal", "Si une plateforme l’exige : une SIM prépayée à votre nom ou une ligne professionnelle dédiée. Pas de numéro jetable ni de service de réception de SMS : souvent interdit et repéré."],
  ["password_manager", "Gestionnaire de mots de passe", "Un mot de passe unique par compte, rangé dans un coffre dédié au persona."],
  ["accounts", "Comptes créés et notés", "Créez les comptes à la main, un par un, et notez-les dans « Comptes »."],
  ["aging", "Vieillissement", "Quelques semaines d’activité passive et progressive (suivre des sujets liés aux centres d’intérêt) avant toute consultation sensible."],
  ["consistency", "Cohérence de la bio", "Même bio et mêmes pseudos d’une plateforme à l’autre ; pas de photo de personne réelle ni de visage IA."],
  ["separation", "Cloisonnement vérifié", "Aucun lien avec vos vrais comptes : ni contact commun, ni appareil, ni IP, ni moyen de paiement."],
  ["exposure", "Contrôle d’exposition", "Lancez Pandite sur le pseudo et l’adresse du persona : rien ne doit mener à vous."],
];

// ---------- catalogue des inscriptions manuelles ----------
let siteGroups;
async function drawSiteCatalog(box, addSite) {
  const section = $("#persona-sites-template").content.firstElementChild.cloneNode(true);
  const groups = $(".persona-site-groups", section);
  const status = $(".persona-sites-status", section);
  box.append(section);

  try {
    siteGroups ??= await fetch("/static/persona_sites.json?v=2").then((response) => {
      if (!response.ok) throw new Error();
      return response.json();
    });
  } catch {
    status.textContent = "Le catalogue est indisponible. Rouvrez la fiche pour réessayer.";
    return;
  }

  for (const { group, sites } of siteGroups) {
    const category = el("details");
    category.append(el("summary", null, group));
    const list = el("ul", "persona-sites-list");
    for (const site of sites) {
      const row = el("li");
      const link = el("a", "persona-site-link", site.linkLabel || "Ouvrir l’inscription");
      link.href = site.url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      link.setAttribute("aria-label", `${link.textContent} pour ${site.name} (nouvel onglet)`);
      const add = el("button", "btn small", "Ajouter au persona");
      add.type = "button";
      add.setAttribute("aria-label", `Ajouter au persona · ${site.name}`);
      add.onclick = () => { status.textContent = addSite(site); };
      const actions = el("div", "persona-site-actions");
      actions.append(link, add);
      row.append(el("h4", null, site.name), el("p", null, site.requirements),
        el("p", "muted", site.opsec), actions);
      list.append(row);
    }
    category.append(list);
    groups.append(category);
  }
}

// ---------- fiche détaillée ----------
async function openDetail(id) {
  let p;
  try { p = await api(`/${id}`); } catch (e) { say(e.message); return; }
  const box = $("#persona-detail");
  box.hidden = false;
  box.replaceChildren();
  const head = el("div", "acc-head");
  head.append(el("h2", null, `${p.profile.first_name} ${p.profile.last_name}`));
  const st = el("select", "field");
  for (const v of ["actif", "en pause", "retiré"]) { const o = el("option", null, v); o.value = v; st.append(o); }
  st.value = p.status; st.setAttribute("aria-label", "État du persona");
  head.append(st);
  box.append(head);
  if (p.version === 1) box.append(el("p", "muted", "Fiche créée avec l’ancienne version : complétez-la puis enregistrez."));

  // identité
  const idSec = el("details", "persona-block");
  idSec.append(el("summary", null, "Identité"));
  const fields = el("div", "persona-fields");
  const v1 = p.profile.first_name === undefined;
  if (!v1) profileForm(fields, p.profile);
  else fields.append(el("p", "muted", "Ancienne fiche sans identité complète : générez-en une nouvelle."));
  idSec.append(fields);
  box.append(idSec);

  // adresse créée + date de revue
  const basics = el("div", "persona-grid");
  const mail = fieldInput("email_created", "text", p.email_created);
  mail.placeholder = "adresse créée à la main";
  const review = fieldInput("review_date", "date", p.review_date || "");
  const lbl = (t, input) => { const l = el("label", "persona-field"); l.append(el("span", null, t), input); return l; };
  basics.append(lbl("Adresse créée", mail), lbl("Prochaine revue", review));
  box.append(basics);

  // comptes
  const accSec = el("section", "persona-block");
  accSec.append(el("h3", null, "Comptes"));
  const table = el("div", "persona-accounts");
  const accounts = p.accounts.map((a) => ({ ...a }));
  const drawAccounts = () => {
    table.replaceChildren();
    accounts.forEach((a, i) => {
      const row = el("div", "persona-account");
      const plat = fieldInput("", "text", a.platform); plat.placeholder = "Plateforme"; plat.setAttribute("aria-label", "Plateforme");
      const handle = fieldInput("", "text", a.handle); handle.placeholder = "Identifiant"; handle.setAttribute("aria-label", "Identifiant");
      const url = fieldInput("", "text", a.url);
      url.type = "url"; url.placeholder = "URL d’inscription"; url.setAttribute("aria-label", "URL d’inscription");
      const created = fieldInput("", "date", a.created || ""); created.setAttribute("aria-label", "Créé le");
      const state = el("select", "field"); state.setAttribute("aria-label", "État");
      for (const v of ["à créer", "actif", "suspendu", "banni", "supprimé"]) { const o = el("option", null, v); o.value = v; state.append(o); }
      state.value = a.state;
      const del = el("button", "btn icon", "×"); del.type = "button"; del.setAttribute("aria-label", "Retirer ce compte");
      plat.oninput = () => { a.platform = plat.value; };
      handle.oninput = () => { a.handle = handle.value; };
      url.oninput = () => { a.url = url.value.trim(); };
      created.oninput = () => { a.created = created.value || null; };
      state.onchange = () => { a.state = state.value; };
      del.onclick = () => { accounts.splice(i, 1); drawAccounts(); };
      row.append(plat, handle, url, created, state, del);
      table.append(row);
    });
  };
  drawAccounts();
  const addAcc = el("button", "btn", "+ Compte"); addAcc.type = "button";
  addAcc.onclick = () => { accounts.push({ platform: "", handle: "", created: null, state: "à créer" }); drawAccounts(); };
  accSec.append(table, addAcc);
  box.append(accSec);
  drawSiteCatalog(box, ({ name, url }) => {
    if (accounts.some((a) => a.platform === name && a.url === url)) return `${name} figure déjà dans les comptes.`;
    if (accounts.length >= 60) return "La fiche contient déjà 60 comptes.";
    accounts.push({ platform: name, url, handle: "", created: null, state: "à créer" });
    drawAccounts();
    return `${name} ajouté aux comptes à créer. Enregistrez la fiche pour conserver la ligne.`;
  });

  // enquêtes (plusieurs)
  const invSec = el("section", "persona-block");
  invSec.append(el("h3", null, "Enquêtes"));
  const inv = fieldInput("", "list", p.investigations);
  inv.placeholder = "Une référence d’enquête par ligne (sans donnée personnelle)";
  inv.setAttribute("aria-label", "Enquêtes");
  invSec.append(inv);
  box.append(invSec);

  // assistant
  const wiz = el("section", "persona-block");
  const checks = { ...(p.checklist || {}) };
  const progress = el("progress"); progress.max = CHECKLIST.length;
  const count = el("span", "muted");
  const update = () => { const n = CHECKLIST.filter(([k]) => checks[k]).length; progress.value = n; count.textContent = `${n}/${CHECKLIST.length}`; };
  const h = el("h3", null, "Monter le sock puppet ");
  h.append(count);
  wiz.append(h, progress);
  const ol = el("ol", "persona-wizard");
  for (const [key, title, help] of CHECKLIST) {
    const li = el("li");
    const lab = el("label");
    const cb = el("input"); cb.type = "checkbox"; cb.checked = !!checks[key];
    cb.onchange = () => { checks[key] = cb.checked; update(); };
    lab.append(cb, el("b", null, ` ${title}`));
    li.append(lab, el("p", "muted", help));
    ol.append(li);
  }
  update();
  wiz.append(ol);
  box.append(wiz);

  // notes
  const notes = fieldInput("", "area", p.notes); notes.rows = 4; notes.setAttribute("aria-label", "Notes");
  const nSec = el("section", "persona-block"); nSec.append(el("h3", null, "Notes"), notes);
  box.append(nSec);

  // actions
  const actions = el("div", "persona-actions");
  const save = el("button", "btn primary", "Enregistrer"); save.type = "button";
  save.onclick = async () => {
    const body = {
      profile: v1 ? undefined : fields.read(), email_created: mail.value.trim(),
      accounts: accounts.filter((a) => a.platform.trim()), investigations: inv.value.split("\n").map((x) => x.trim()).filter(Boolean),
      checklist: checks, notes: notes.value, review_date: review.value || null, status: st.value,
    };
    if (v1) { say("Générez d’abord une identité complète pour cette ancienne fiche."); return; }
    try { await api(`/${p.id}`, { method: "PUT", body }); say("Persona enregistré."); await refresh(); openDetail(p.id); }
    catch (e) { say(e.message); }
  };
  const expo = (value, what) => {
    const b = el("button", "btn", `Contrôler ${what}`); b.type = "button";
    b.disabled = !value;
    b.title = value ? `Recherche Pandite sur ${value}` : `Aucun ${what} renseigné`;
    b.onclick = async () => {
      window.open(`/?q=${encodeURIComponent(value)}`, "_blank", "noopener");
      try { await api(`/${p.id}/journal`, { method: "POST", body: { action: `Contrôle d’exposition : ${what}` } }); } catch {}
    };
    return b;
  };
  const del = el("button", "btn danger", "Supprimer"); del.type = "button";
  del.onclick = async () => {
    if (!confirm("Supprimer définitivement ce persona et son journal ?")) return;
    try { await api(`/${p.id}`, { method: "DELETE" }); box.hidden = true; say("Persona supprimé."); await refresh(); }
    catch (e) { say(e.message); }
  };
  actions.append(save, expo(p.profile.usernames?.[0], "le pseudo"), expo(p.email_created, "l’adresse"), del);
  box.append(actions);

  // journal
  const jSec = el("details", "persona-block");
  const jSummary = el("summary", null, `Journal (${p.journal.length})`);
  jSec.append(jSummary);
  const jl = el("ol", "persona-journal");
  function showJournal(entries) {
    jSummary.textContent = `Journal (${entries.length})`;
    jl.replaceChildren(...[...entries].reverse().map((entry) => {
      const row = el("li");
      const time = el("time", "mono", entry.at.replace("T", " ").slice(0, 16) + " UTC");
      time.dateTime = entry.at;
      row.append(time, ` ${entry.action}`);
      return row;
    }));
  }
  showJournal(p.journal);
  const jf = el("form", "persona-grid");
  const ji = fieldInput("", "text", ""); ji.placeholder = "Action effectuée"; ji.required = true; ji.maxLength = 500;
  ji.setAttribute("aria-label", "Action effectuée");
  const jb = el("button", "btn", "Ajouter"); jb.type = "submit";
  jf.append(ji, jb);
  jf.onsubmit = async (e) => {
    e.preventDefault();
    jb.disabled = true;
    journalStatus.textContent = "";
    try {
      const updated = await api(`/${p.id}/journal`, { method: "POST", body: { action: ji.value } });
      showJournal(updated.journal);
      ji.value = "";
      ji.focus();
      journalStatus.textContent = "Action ajoutée au journal.";
    } catch (err) {
      journalStatus.textContent = err.message;
    } finally {
      jb.disabled = false;
    }
  };
  const journalStatus = el("p", "muted");
  journalStatus.setAttribute("role", "status");
  jSec.append(jl, jf, journalStatus);
  box.append(jSec);
  box.scrollIntoView({ behavior: "smooth", block: "start" });
}

// ---------- démarrage ----------
(async () => {
  try {
    await refresh();
    $("#persona-create").hidden = false;
    $("#persona-saved").hidden = false;
    await initGenerator();
  } catch (e) { say(e.message); }
})();

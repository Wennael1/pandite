"use strict";

const $ = (s) => document.querySelector(s);

async function api(method, url, body) {
  const res = await fetch(url, {
    method,
    headers: body ? { "Content-Type": "application/json" } : {},
    body: body ? JSON.stringify(body) : undefined,
  });
  let data = {};
  try { data = await res.json(); } catch {}
  if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : `Erreur ${res.status}`);
  return data;
}

function renderGoogle(acc) {
  const g = acc.google;
  const st = $("#g-status");
  st.textContent = g ? "connecté" : acc.ghunt_available ? "non connecté" : "GHunt non installé sur le serveur";
  st.className = "status " + (g ? "found" : "notfound");
  $("#g-connected").hidden = !g;
  $("#g-form").hidden = !!g || !acc.ghunt_available;
  $("#g-unavailable").hidden = !!g || acc.ghunt_available;
  if (g) $("#g-who").textContent = [g.name, g.email].filter(Boolean).join(" · ") || "compte Google";
  $("#g-submit").disabled = !acc.ghunt_available;
}

function renderKeys(acc) {
  const tpl = $("#key-tpl");
  $("#key-list").replaceChildren(...acc.keys.map((k) => {
    const card = tpl.content.firstElementChild.cloneNode(true);
    card.id = k.name;
    card.querySelector(".k-name").textContent = k.label;
    const help = card.querySelector(".k-help");
    help.href = k.help_url;
    help.textContent = `Obtenir gratuitement · ${k.label}`;
    card.querySelector(".k-why").textContent = k.why;
    const f = card.querySelector("form");
    const input = f.querySelector("input");
    input.setAttribute("aria-label", k.client_label || k.label);
    const secret = k.client_label ? input.cloneNode() : null;
    if (secret) {
      secret.setAttribute("aria-label", "Secret client");
      input.after(secret);
    }
    const save = f.querySelector('button[type="submit"]');
    const del = f.querySelector(".k-del");
    const test = f.querySelector(".k-test");
    const err = card.querySelector(".k-error");
    const status = card.querySelector(".k-status");
    const showState = (isSet) => {
      input.placeholder = k.client_label || (isSet ? "•••••••• (enregistrée)" : "Collez la clé");
      if (secret) secret.placeholder = "Secret client";
      del.hidden = !isSet;
      test.hidden = !isSet || !k.testable;
      status.textContent = isSet ? "Clé enregistrée · vérification non confirmée." : "Aucune clé enregistrée.";
    };
    showState(k.set);
    const path = `/api/account/keys/${k.name}`;
    const attempt = async (method, body, verify = false) => {
      err.hidden = true;
      const previousStatus = status.textContent;
      if (verify) status.textContent = "Vérification auprès de GitHub…";
      input.readOnly = save.disabled = del.disabled = test.disabled = true;
      if (secret) secret.readOnly = true;
      try {
        await api(method, verify ? `${path}/test` : path, body);
        if (verify) {
          status.textContent = "Clé enregistrée · vérifiée auprès de GitHub.";
          return;
        }
        const saved = method === "PUT";
        showState(saved);
        input.value = "";
        if (secret) secret.value = "";
        if (!saved) status.textContent = "Clé supprimée.";
        if (!saved) input.focus();
      } catch (ex) {
        status.textContent = verify ? "Clé enregistrée · vérification non confirmée." : previousStatus;
        err.textContent = `Échec de l’opération. ${ex.message}`;
        err.hidden = false;
      } finally {
        input.readOnly = save.disabled = del.disabled = test.disabled = false;
        if (secret) secret.readOnly = false;
      }
    };
    f.addEventListener("submit", (e) => {
      e.preventDefault();
      if (save.disabled || !input.value.trim()) return;
      if (!secret) {
        attempt("PUT", { value: input.value });
      } else if (secret.value.trim()) {
        attempt("PUT", { value: `${input.value.trim()}:${secret.value.trim()}` });
      }
    });
    del.addEventListener("click", () => attempt("DELETE"));
    test.addEventListener("click", () => attempt("POST", undefined, true));
    return card;
  }));
}

async function load() {
  const acc = await api("GET", "/api/account");
  renderGoogle(acc);
  renderKeys(acc);
}

const wikimediaPath = "/api/account/wikimedia";
const contact = $("#w-contact");
const contactSave = $("#w-save");
const contactDelete = $("#w-delete");
const contactError = $("#w-error");

async function updateContact(method, body) {
  contactError.textContent = "";
  contact.readOnly = true;
  contactSave.disabled = true;
  contactDelete.disabled = true;
  try {
    const state = await api(method, wikimediaPath, body);
    const status = $("#w-status");
    status.textContent = state.set ? "enregistré" : method === "DELETE" ? "supprimé" : "non renseigné";
    status.className = "status " + (state.set ? "found" : "notfound");
    contact.placeholder = state.contact || "";
    contact.value = "";
    contact.disabled = false;
    contactDelete.hidden = !state.set;
    if (method === "DELETE") contact.focus();
  } catch (ex) {
    contactError.textContent = ex.message;
  } finally {
    contact.readOnly = false;
    contactSave.disabled = contact.disabled;
    contactDelete.disabled = false;
  }
}

$("#w-form").addEventListener("submit", (e) => {
  e.preventDefault();
  if (!contactSave.disabled) updateContact("PUT", { value: contact.value });
});
contactDelete.addEventListener("click", () => updateContact("DELETE"));
updateContact("GET");

// onglets Firefox / manuel
for (const b of document.querySelectorAll(".acc-tabs .tab")) {
  b.addEventListener("click", () => {
    document.querySelectorAll(".acc-tabs .tab").forEach((x) => {
      x.classList.toggle("active", x === b);
      x.setAttribute("aria-selected", String(x === b));
      x.tabIndex = x === b ? 0 : -1;
    });
    document.querySelectorAll(".acc-panel").forEach((el) => { el.hidden = el.dataset.method !== b.dataset.method; });
  });
}
// flèches gauche / droite entre les deux onglets
document.querySelector(".acc-tabs").addEventListener("keydown", (e) => {
  if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
  const tabs = [...document.querySelectorAll(".acc-tabs .tab")];
  const next = tabs[(tabs.indexOf(document.activeElement) + (e.key === "ArrowRight" ? 1 : tabs.length - 1)) % tabs.length];
  next.click(); next.focus(); e.preventDefault();
});
// Firefox par défaut seulement si on est déjà dans Firefox
if (!/firefox/i.test(navigator.userAgent)) document.querySelector('.acc-tabs .tab[data-method="manual"]').click();

$("#g-login").addEventListener("submit", async (e) => {
  e.preventDefault();
  const err = $("#g-error");
  err.hidden = true;
  const btn = $("#g-submit");
  btn.disabled = true;
  btn.querySelector("span").textContent = "Connexion…";
  try {
    await api("POST", "/api/account/google", { token: $("#g-token").value });
    $("#g-token").value = "";
    try { localStorage.setItem("google-banner", "done"); } catch {}
    await load();
  } catch (ex) {
    err.textContent = ex.message;
    err.hidden = false;
  } finally {
    btn.disabled = false;
    btn.querySelector("span").textContent = "Connecter";
  }
});

$("#g-logout").addEventListener("click", async () => {
  const err = $("#g-logout-error");
  err.hidden = true;
  try { await api("DELETE", "/api/account/google"); await load(); }
  catch (ex) { err.textContent = `Déconnexion impossible : ${ex.message}`; err.hidden = false; }
});

load().then(() => {
  const card = document.getElementById(location.hash.slice(1));
  if (card?.classList.contains("key-card")) card.scrollIntoView();
}).catch((e) => {
  $("#g-status").textContent = e.message;
  const error = $("#keys-error");
  error.textContent = e.message;
  error.hidden = false;
});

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
  $("#g-form").hidden = !!g;
  if (g) $("#g-who").textContent = [g.name, g.email].filter(Boolean).join(" · ") || "compte Google";
  $("#g-submit").disabled = !acc.ghunt_available;
}

function renderKeys(acc) {
  const tpl = $("#key-tpl");
  $("#key-list").replaceChildren(...acc.keys.map((k) => {
    const f = tpl.content.firstElementChild.cloneNode(true);
    f.querySelector(".k-name").textContent = k.label;
    f.querySelector(".k-help").href = k.help_url;
    f.querySelector(".k-why").textContent = k.why;
    const input = f.querySelector("input");
    input.placeholder = k.set ? "•••••••• (enregistrée)" : "collez la clé";
    const del = f.querySelector(".k-del");
    del.hidden = !k.set;
    const err = f.querySelector(".k-error");
    // chaque échec s'affiche sous la clé concernée (avant : rejet silencieux)
    const attempt = async (method, body) => {
      err.hidden = true;
      try { await api(method, `/api/account/keys/${k.name}`, body); await load(); }
      catch (ex) { err.textContent = `Échec : ${ex.message}`; err.hidden = false; }
    };
    f.addEventListener("submit", (e) => {
      e.preventDefault();
      if (input.value.trim()) attempt("PUT", { value: input.value });
    });
    del.addEventListener("click", () => attempt("DELETE"));
    return f;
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

load().catch((e) => { $("#g-status").textContent = e.message; });

"use strict";
// Accord sur les conditions d'utilisation : commun aux écrans qui interrogent le serveur (Enquête, Historique,
// Rapport). Le serveur le vérifie aussi (require_terms) ; ici, on attend l'accord avant toute requête qui en dépend.

let markTermsAccepted;
const termsAccepted = new Promise((resolve) => { markTermsAccepted = resolve; });
let excludedSites = new Map();

const TERMS_HTML = `
  <div class="dialog-head"><h2 id="terms-title" tabindex="-1" autofocus>Conditions d’utilisation</h2></div>
  <div id="terms-content">
    <p>PANDITE lit des informations <b>publiques</b>. Même publiques, ce sont des données personnelles :
      rechercher une personne est encadré par la loi (RGPD, Code pénal).</p>
    <p><b>Autorisé :</b> vous-même, une personne qui vous a donné son accord, des comptes fictifs d'exercice (TP, CTF),
      un domaine que vous gérez.</p>
    <p><b>Interdit :</b> rechercher ou surveiller quelqu'un à son insu, harceler, usurper une identité, divulguer
      de quoi localiser une personne.</p>
    <p class="muted">L'historique de vos recherches est gardé <span id="terms-days">30</span> jours sur le serveur,
      puis supprimé. Vous pouvez l'effacer à tout moment.</p>
    <label class="terms-check"><input type="checkbox" id="terms-check">
      J'ai lu les <a href="/mentions-legales" target="_blank" rel="noopener">conditions d'utilisation</a> et je m'engage à les respecter.</label>
  </div>
  <p class="error" id="terms-error" role="alert" hidden></p>
  <div class="dialog-actions">
    <button class="btn primary" id="terms-accept" type="button" disabled>Accepter et continuer</button>
  </div>`;

function termsDialog() {
  let d = document.getElementById("terms-dialog");
  if (!d) {
    d = document.createElement("dialog");
    d.className = "terms-dialog";
    d.id = "terms-dialog";
    d.setAttribute("aria-labelledby", "terms-title");
    d.innerHTML = TERMS_HTML;
    document.body.append(d);
    d.addEventListener("cancel", (e) => e.preventDefault()); // Échap ne contourne pas l'accord
    const check = d.querySelector("#terms-check"), accept = d.querySelector("#terms-accept");
    const error = d.querySelector("#terms-error");
    check.addEventListener("change", () => { accept.disabled = !check.checked; });
    accept.addEventListener("click", async () => {
      accept.disabled = true;
      try {
        const r = await fetch("/api/terms", { method: "POST" });
        if (!r.ok) throw new Error();
        error.hidden = true;
        markTermsAccepted();
        d.close();
      } catch {
        accept.disabled = false;
        error.textContent = "L'accord n'a pas pu être enregistré (serveur injoignable ?). Réessayez.";
        error.hidden = false;
      }
    });
  }
  return d;
}

function showTerms() {
  const d = termsDialog();
  if (!d.open) d.showModal();
}

// état de l'accord et durée de conservation de l'historique (GET /api/terms)
const termsInfo = fetch("/api/terms").then((r) => r.json()).catch(() => ({}));
termsInfo.then(async (t) => {
  excludedSites = new Map(Object.entries(t.excluded_sites || {}));
  if (!("accepted" in t)) return; // serveur injoignable : les requêtes suivantes le diront
  if (t.accepted) { markTermsAccepted(); return; }
  const d = termsDialog();
  if (t.history_days) d.querySelector("#terms-days").textContent = t.history_days;
  // Le dialogue est centré : un changement de police après l'ouverture déplace tout son contenu.
  await document.fonts.load('14px Inter').catch(() => {});
  showTerms();
});

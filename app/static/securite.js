import { authRequest, authState } from "./auth.js";

const $ = (selector) => document.querySelector(selector);
const protectionForm = $("#protection-form");
const passwordForm = $("#password-form");
const toggle = $("#protection");
const status = $("#security-status");
const error = $("#security-error");

function showError(message) {
  error.textContent = message;
  error.hidden = false;
}

authState.then((state) => {
  if (state.enabled && !state.authenticated) {
    location.replace("/connexion");
    return;
  }
  toggle.checked = state.enabled;
  $("#security-create").hidden = state.has_password || !state.can_create;
  protectionForm.hidden = passwordForm.hidden = !state.has_password;
  const newStatus = sessionStorage.getItem("pandite-security-status");
  if (newStatus) {
    sessionStorage.removeItem("pandite-security-status");
    status.textContent = newStatus;
    status.hidden = false;
  }
}).catch(() => showError("Impossible de charger les réglages de sécurité."));

protectionForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = event.submitter;
  button.disabled = true;
  error.hidden = status.hidden = true;
  try {
    await authRequest("/api/securite/protection", "PUT", {
      enabled: toggle.checked,
      current: $("#protection-current").value,
    });
    sessionStorage.setItem("pandite-security-status", toggle.checked ? "Protection activée." : "Protection désactivée.");
    location.reload();
  } catch (err) {
    showError(err.message);
    button.disabled = false;
  }
});

passwordForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = event.submitter;
  button.disabled = true;
  error.hidden = status.hidden = true;
  try {
    await authRequest("/api/securite/mot-de-passe", "PUT", {
      current: $("#password-current").value,
      password: $("#password-new").value,
      confirmation: $("#password-confirm").value,
    });
    passwordForm.reset();
    status.textContent = "Mot de passe changé. Les autres sessions ont été fermées.";
    status.hidden = false;
  } catch (err) {
    showError(err.message);
  } finally {
    button.disabled = false;
  }
});

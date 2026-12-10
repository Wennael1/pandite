import { authRequest, authState } from "./auth.js";

const $ = (selector) => document.querySelector(selector);
const form = $("#login-form");
const password = $("#password");
const confirmation = $("#confirmation");
const button = $("#login-submit");
const error = $("#login-error");
let creating = false;

function showError(message) {
  error.textContent = message;
  error.hidden = false;
}

authState.then((state) => {
  if (state.authenticated || (state.has_password && !state.enabled)) {
    location.replace("/");
    return;
  }
  creating = state.can_create;
  if (!state.has_password && !creating) {
    showError("Le premier mot de passe doit être créé depuis le serveur.");
    return;
  }
  if (creating) {
    $("#login-title").textContent = "Créer le mot de passe";
    $("#login-info").textContent = "Choisissez un mot de passe d’au moins 10 caractères.";
    $("#login-info").hidden = false;
    $("#confirm-label").hidden = false;
    confirmation.disabled = false;
    password.autocomplete = "new-password";
    password.minLength = confirmation.minLength = 10;
    button.textContent = "Créer et se connecter";
  }
  form.hidden = false;
  password.focus();
}).catch(() => showError("Impossible de joindre le serveur. Actualisez la page."));

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  error.hidden = true;
  button.disabled = true;
  try {
    await authRequest("/api/connexion", "POST", {
      password: password.value,
      confirmation: creating ? confirmation.value : undefined,
      remember: $("#remember").checked,
    });
    location.replace("/");
  } catch (err) {
    showError(err.message);
    button.disabled = false;
  }
});

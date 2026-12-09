import { authRequest } from "/static/auth.js";

const endpoint = "/api/personas";
const creation = document.querySelector("#persona-create");
const saved = document.querySelector("#persona-saved");
const empty = document.querySelector("#persona-empty");
const list = document.querySelector("#persona-list");
const status = document.querySelector("#persona-status");
const terms = document.querySelector("#persona-terms");
const fields = document.querySelector("#tracking-fields");
const template = document.querySelector("#persona-card");
const dateTime = new Intl.DateTimeFormat("fr-FR", { dateStyle: "short", timeStyle: "medium" });

function setupTracking(form, persona) {
  form.prepend(fields.content.cloneNode(true));
  if (persona) {
    for (const field of ["objective", "investigation", "end_date"]) {
      form.elements[field].value = persona[field];
    }
  }
}

async function perform(container, action) {
  const buttons = [...container.querySelectorAll("button")];
  buttons.forEach((button) => { button.disabled = true; });
  status.textContent = "";
  try {
    await action();
  } catch (error) {
    status.textContent = error.message;
  } finally {
    buttons.forEach((button) => { button.disabled = false; });
  }
}

function renderJournal(target, entries) {
  target.replaceChildren(...entries.map((entry) => {
    const item = document.createElement("li");
    const timestamp = document.createElement("time");
    timestamp.dateTime = entry.at;
    timestamp.textContent = dateTime.format(new Date(entry.at));
    item.append(timestamp, " · ", entry.action);
    return item;
  }));
}

function renderCard(persona) {
  const card = template.content.firstElementChild.cloneNode(true);
  const url = `${endpoint}/${persona.id}`;
  const journal = card.querySelector("[data-journal]");
  const expired = card.querySelector("[data-expired]");
  for (const field of card.querySelectorAll("[data-profile]")) {
    const value = persona.profile[field.dataset.profile];
    field.textContent = Array.isArray(value) ? value.join(" · ") : value;
  }
  expired.hidden = !persona.expired;
  renderJournal(journal, persona.journal);

  const tracking = card.querySelector(".tracking-form");
  setupTracking(tracking, persona);
  tracking.addEventListener("submit", (event) => {
    event.preventDefault();
    const data = Object.fromEntries(new FormData(tracking));
    perform(card, async () => {
      const updated = await authRequest(url, "PUT", data);
      expired.hidden = !updated.expired;
      renderJournal(journal, updated.journal);
      status.textContent = "Suivi enregistré.";
    });
  });

  const journalForm = card.querySelector(".journal-form");
  journalForm.addEventListener("submit", (event) => {
    event.preventDefault();
    const data = Object.fromEntries(new FormData(journalForm));
    perform(card, async () => {
      const updated = await authRequest(`${url}/journal`, "POST", data);
      renderJournal(journal, updated.journal);
      journalForm.reset();
      status.textContent = "Action ajoutée au journal.";
    });
  });

  card.querySelector("[data-search]").addEventListener("click", () => {
    perform(card, async () => {
      await authRequest(`${url}/journal`, "POST", { action: "Contrôle du pseudo demandé dans Pandite" });
      const params = new URLSearchParams({ q: persona.profile.username, type: "username" });
      location.assign(`/?${params}`);
    });
  });

  card.querySelector("[data-delete]").addEventListener("click", () => {
    if (!confirm("Supprimer cette fiche et son journal ?")) return;
    perform(card, async () => {
      await authRequest(url, "DELETE");
      card.remove();
      empty.hidden = list.childElementCount > 0;
      status.textContent = "Persona supprimé.";
    });
  });
  return card;
}

async function load() {
  try {
    const consent = await authRequest("/api/terms");
    terms.hidden = consent.accepted;
    if (!consent.accepted) return;
    const personas = await authRequest(endpoint);
    list.replaceChildren(...personas.map(renderCard));
    empty.hidden = personas.length > 0;
    creation.hidden = false;
    saved.hidden = false;
  } catch (error) {
    status.textContent = error.message;
  }
}

const form = creation.querySelector("form");
setupTracking(form);
form.addEventListener("submit", (event) => {
  event.preventDefault();
  const data = Object.fromEntries(new FormData(form));
  perform(form, async () => {
    const persona = await authRequest(endpoint, "POST", data);
    list.prepend(renderCard(persona));
    empty.hidden = true;
    form.reset();
    status.textContent = "Fiche fictive créée.";
  });
});

load();

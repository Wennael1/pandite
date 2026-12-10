import { authRequest } from "./auth.js";

const engines = [
  ["Google", "https://www.google.com/search", "q"],
  ["Bing", "https://www.bing.com/search", "q"],
  ["DuckDuckGo", "https://duckduckgo.com/", "q"],
  ["Startpage", "https://www.startpage.com/sp/search", "query"],
  ["Yandex", "https://yandex.com/search/", "text"],
];

const $ = (id) => document.getElementById(id);
const form = $("dork-form");
const fields = form.elements;
const error = $("dork-error");
const output = $("dork-output");
const queryField = $("dork-expression");
const results = $("dork-results");
const local = $("dork-searxng");
const copyStatus = $("dork-copy-status");
let templates;

function showError(message) {
  error.textContent = message;
  error.hidden = false;
}

function setTemplates() {
  const options = templates[fields.type.value].map((label, index) => new Option(label, index));
  fields.template.replaceChildren(new Option("Requête libre", ""), ...options);
  const isPhone = fields.type.value === "phone";
  fields.target.inputMode = isPhone ? "tel" : "text";
  fields.exact.closest("label").hidden = isPhone;
}

async function setup() {
  const consent = await authRequest("/api/terms");
  if (!consent.accepted) {
    $("dork-terms").hidden = false;
    return;
  }
  const catalog = await authRequest("/api/dorks");
  templates = catalog.templates;
  setTemplates();
  fields.filetype.append(...catalog.filetypes.map((type) => new Option(type.toUpperCase(), type)));
  local.hidden = !catalog.searxng;
  $("dork-config").hidden = catalog.searxng;
  $("dork-builder").hidden = false;
}

function clearOutput() {
  error.hidden = true;
  output.hidden = true;
  results.hidden = true;
  copyStatus.textContent = "";
}

form.addEventListener("input", clearOutput);
fields.type.addEventListener("change", setTemplates);

function showQuery(query) {
  queryField.value = query;
  const links = engines.map(([name, base, key]) => {
    const url = new URL(base);
    url.searchParams.set(key, query);
    const link = document.createElement("a");
    link.className = "btn";
    link.href = url.href;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    link.textContent = name;
    return link;
  });
  $("dork-engines").replaceChildren(...links);
  output.hidden = false;
}

function showResults(items) {
  results.hidden = false;
  const matches = items.filter((item) => item.exists);
  const errors = items.filter((item) => item.error).map((item) => item.error);
  $("dork-summary").textContent = errors.join(" ") || (
    matches.length ? `${matches.length} mention(s) possible(s).` : "Aucune mention correspondante."
  );
  $("dork-matches").replaceChildren(...matches.map((item) => {
    const entry = document.createElement("li");
    const link = document.createElement("a");
    link.href = item.url;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    link.textContent = item.platform;
    entry.append(link);
    if (item.data.extrait) {
      const excerpt = document.createElement("p");
      excerpt.textContent = item.data.extrait;
      entry.append(excerpt);
    }
    return entry;
  }));
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  clearOutput();
  const data = Object.fromEntries(new FormData(form));
  data.exact = fields.exact.checked;
  data.template = data.template === "" ? null : Number(data.template);
  data.after ||= null;
  data.before ||= null;
  data.search = event.submitter === local;
  const controls = form.querySelector("fieldset");
  controls.disabled = true;
  form.setAttribute("aria-busy", "true");
  try {
    const response = await authRequest("/api/dorks", "POST", data);
    showQuery(response.query);
    if (data.search) showResults(response.results);
  } catch (err) {
    showError(err.message);
  } finally {
    form.removeAttribute("aria-busy");
    controls.disabled = false;
  }
});

$("dork-copy").addEventListener("click", async () => {
  try {
    if (navigator.clipboard) {
      await navigator.clipboard.writeText(queryField.value);
    } else {
      queryField.select();
      if (!document.execCommand("copy")) throw new Error();
    }
    copyStatus.textContent = "Requête copiée.";
  } catch {
    queryField.select();
    copyStatus.textContent = "La requête est sélectionnée. Copiez-la avec votre navigateur.";
  }
});

setup().catch((err) => showError(err.message));

"use strict";

const panditeAI = (() => {
  const providers = {
    anthropic: "Anthropic", openai: "OpenAI", mistral: "Mistral", compatible: "Compatible OpenAI",
  };
  const get = (id) => document.getElementById(id);
  const clip = (value, limit) => typeof value === "string"
    ? value.trim().slice(0, limit).replace(/[\uD800-\uDBFF]$/, "") : "";

  async function api(path, method = "GET", data) {
    const response = await fetch("/api/ai/" + path, {
      method,
      ...(data && { headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) }),
    });
    if (response.status === 204) return null;
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail || "La demande IA a échoué.");
    return result;
  }

  function summary(action, entries, redacted, max, meta) {
    const selected = entries.slice(0, 40);
    const raw = selected.map(({ result, level, evidence }, index) => ({
      identifiant: (action === "rapport" ? "S" : "R") + (index + 1),
      plateforme: result.platform,
      pseudo: result.data?.username,
      niveau: level,
      sources: [...new Set([result.module, result.evidence_url, result.url].filter(Boolean))],
      extraits: [evidence || result.confirmation_reason, result.created_at && "Création : " + result.created_at,
        result.data?.snippet, result.data?.description, result.data?.bio ?? result.data?.about],
    }));
    // Les cibles, noms et images restent dans le navigateur, comme contexte pour l'expurgation.
    const fields = redacted ? redactExport({
      meta, cibles: selected.map((entry) => entry.query),
      images: selected.map(({ result }) => [result.data?.avatar, result.data?.profile_photo, result.data?.image]),
      profiles: selected.map(({ result }) => ({ category: result.category, url: result.url, data: result.data })),
      rows: raw,
    }, { redactKeys: false }).rows : raw;
    const rows = fields.map((row, index) => ({
      identifiant: raw[index].identifiant, plateforme: clip(row.plateforme, 100),
      pseudo: clip(row.pseudo, 150), niveau: clip(row.niveau, 100),
      sources: row.sources.map((v) => clip(v, 350)).filter(Boolean),
      extraits: row.extraits.map((v) => clip(v, 220)).filter(Boolean),
    }));
    const serialize = () => JSON.stringify({
      resultats: rows, resultats_non_inclus: entries.length - rows.length,
    }, null, 2);
    let content = serialize();
    while (content.length > max && rows.length) {
      rows.pop();
      content = serialize();
    }
    return content;
  }

  function makeDialog() {
    const dialog = document.createElement("dialog");
    dialog.id = "ai-dialog";
    dialog.setAttribute("aria-labelledby", "ai-dialog-title");
    dialog.innerHTML = `
      <div class="dialog-head"><h2 id="ai-dialog-title">Vérifier l’envoi à l’IA</h2></div>
      <p id="ai-destination"></p>
      <label class="terms-check" id="ai-redaction-option">
        <input id="ai-redacted" type="checkbox" checked> Version expurgée
      </label>
      <p class="muted" id="ai-preview-note">Vérifiez les identifiants visibles avant d’envoyer.</p>
      <div class="ai-preview" tabindex="0" role="region" aria-label="Texte exact envoyé">
        <h3>Instruction système</h3>
        <pre id="ai-system"></pre>
        <h3>Message utilisateur</h3>
        <pre id="ai-content"></pre>
      </div>
      <label class="terms-check">
        <input id="ai-confirmed" type="checkbox"> Je confirme l’envoi du texte affiché à ce fournisseur.
      </label>
      <p id="ai-dialog-status" role="status"></p>
      <form class="dialog-actions" method="dialog">
        <button class="btn" id="ai-cancel" type="submit" autofocus>Annuler</button>
        <button class="btn primary" id="ai-send" type="button" disabled>Envoyer</button>
      </form>`;
    document.body.append(dialog);
    return dialog;
  }

  async function confirmSend(action, entries = [], meta = {}) {
    const settings = await api("config");
    const config = settings.configuration;
    if (!config) return undefined;
    const test = action === "test";
    const dialog = makeDialog();
    const confirm = get("ai-confirmed");
    const redact = get("ai-redacted");
    const send = get("ai-send");
    const cancel = get("ai-cancel");
    const status = get("ai-dialog-status");
    const preview = get("ai-content");
    get("ai-destination").textContent = [providers[config.provider], config.model, config.base_url]
      .filter(Boolean).join(" · ");
    get("ai-system").textContent = settings.prompts[action];
    get("ai-redaction-option").hidden = get("ai-preview-note").hidden = test;
    const updatePreview = () => {
      confirm.checked = false;
      send.disabled = true;
      preview.textContent = test ? settings.test_content : summary(action, entries, redact.checked, settings.max_content, meta);
    };
    updatePreview();
    redact.addEventListener("change", updatePreview);
    confirm.addEventListener("change", () => { send.disabled = !confirm.checked; });
    return new Promise((resolve) => {
      let pending = false;
      let result = null;
      dialog.addEventListener("cancel", (event) => { if (pending) event.preventDefault(); });
      dialog.addEventListener("close", () => { dialog.remove(); resolve(result); });
      send.addEventListener("click", async () => {
        if (pending || !confirm.checked) return;
        const body = { revision: config.revision, confirmed: true };
        if (!test) Object.assign(body, { action, content: preview.textContent, redacted: redact.checked });
        pending = true;
        send.disabled = cancel.disabled = redact.disabled = confirm.disabled = true;
        status.textContent = "Envoi en cours…";
        try {
          result = await api(test ? "test" : "analyze", "POST", body);
          dialog.close();
        } catch (error) {
          status.textContent = error.message;
          pending = false;
          cancel.disabled = redact.disabled = confirm.disabled = false;
          confirm.checked = false;
        }
      });
      dialog.showModal();
    });
  }

  async function run(button, status, action, entries, meta) {
    button.disabled = true;
    status.textContent = "";
    try {
      const result = await confirmSend(action, entries, meta);
      if (result === undefined) {
        const link = document.createElement("a");
        link.href = "/comptes#assistant-ia";
        link.textContent = "Configurer l’Assistant IA dans Mes comptes";
        status.replaceChildren(link);
      }
      return result;
    } catch (error) {
      status.textContent = error.message;
      return null;
    } finally {
      button.disabled = false;
    }
  }

  function accounts() {
    const form = get("ai-config");
    const provider = get("ai-provider"), model = get("ai-model"), base = get("ai-base"), key = get("ai-key");
    const status = get("ai-account-status");
    const test = get("ai-test"), remove = get("ai-delete"), save = get("ai-save");
    const suggestions = { anthropic: "claude-sonnet-5-5", mistral: "mistral-large-latest" };
    let saved = null;
    let busy = true;

    function syncFields() {
      const compatible = provider.value === "compatible";
      const existingKey = saved?.key_set && provider.value === saved.configuration.provider
        && (!compatible || base.value.trim().replace(/\/+$/, "") === saved.configuration.base_url);
      get("ai-base-field").hidden = !compatible;
      base.required = compatible;
      key.required = !compatible && !existingKey;
      key.placeholder = existingKey ? "Clé enregistrée" : compatible ? "Facultative pour Ollama" : "Collez votre clé";
      model.placeholder = suggestions[provider.value] || "Saisissez le nom du modèle";
      const dirty = provider.value !== saved?.configuration?.provider || model.value.trim() !== saved?.configuration?.model
        || (compatible && base.value.trim() !== saved?.configuration?.base_url) || Boolean(key.value);
      save.disabled = busy || !dirty;
      test.disabled = busy || !saved?.configuration || dirty;
      remove.disabled = busy || !saved?.configuration;
    }

    function show(settings) {
      saved = settings;
      const config = settings?.configuration;
      provider.value = config?.provider || "anthropic";
      model.value = config?.model || suggestions[provider.value] || "";
      base.value = config?.base_url || "";
      key.value = "";
      syncFields();
    }

    async function manage(callback) {
      if (busy) return;
      busy = true;
      syncFields();
      status.textContent = "";
      try {
        await callback();
      } catch (error) {
        status.textContent = error.message;
      } finally {
        busy = false;
        syncFields();
      }
    }

    provider.addEventListener("change", () => {
      model.value = provider.value === saved?.configuration?.provider
        ? saved.configuration.model : suggestions[provider.value] || "";
      key.value = "";
      syncFields();
    });
    form.addEventListener("input", syncFields);
    form.addEventListener("submit", (event) => {
      event.preventDefault();
      const missing = [[model, "Indiquez le nom du modèle."], [base, "Indiquez l’adresse du serveur IA."],
        [key, "Saisissez la clé API du fournisseur."]].find(([field]) => field.required && !field.value.trim());
      if (missing) {
        const [field, message] = missing;
        status.textContent = message;
        field.focus();
        return;
      }
      manage(async () => {
        show(await api("config", "PUT", {
          provider: provider.value, model: model.value.trim(),
          base_url: provider.value === "compatible" ? base.value.trim() : "", api_key: key.value,
        }));
        status.textContent = "Configuration enregistrée.";
      });
    });
    remove.addEventListener("click", () => manage(async () => {
      await api("config", "DELETE");
      show(null);
      status.textContent = "Configuration supprimée.";
    }));
    test.addEventListener("click", () => manage(async () => {
      if (await confirmSend("test")) status.textContent = "Le fournisseur a répondu au test.";
    }));

    const journal = get("ai-journal");
    journal.addEventListener("toggle", async () => {
      if (!journal.open) return;
      const list = get("ai-journal-entries");
      try {
        const entries = await api("audit");
        list.replaceChildren(...entries.map((entry) => {
          const item = document.createElement("li");
          item.textContent = [entry.at, providers[entry.provider], entry.model, `${entry.characters} caractères`,
            entry.redacted ? "Expurgé" : "Non expurgé", entry.sha256].join(" · ");
          return item;
        }));
        get("ai-journal-status").textContent = entries.length ? "" : "Aucun envoi enregistré.";
      } catch (error) {
        get("ai-journal-status").textContent = error.message;
      }
    });
    termsAccepted.then(async () => {
      busy = false;
      await manage(async () => show(await api("config")));
    });
  }

  if (get("ai-config")) accounts();
  return { run };
})();

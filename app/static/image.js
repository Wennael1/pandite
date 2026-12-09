"use strict";

// Analyse d'image (IMINT / GEOINT), partagée par la barre de recherche (index.html) et la page /image.
// Isolé dans une fonction : js/core.js définit aussi `$` et `el`.
window.imint = (() => {
  const $ = (s) => document.querySelector(s);
  const LABELS = {
    Make: "Fabricant", Model: "Appareil", LensModel: "Objectif", Software: "Logiciel",
    DateTimeOriginal: "Prise de vue", DateTime: "Modifiée le", OffsetTimeOriginal: "Fuseau", Artist: "Auteur",
    Copyright: "Copyright", ImageDescription: "Description", XPAuthor: "Auteur (Windows)", XPComment: "Commentaire",
    BodySerialNumber: "N° de série du boîtier",
  };
  const ENGINE = { google_lens: "Google Lens", yandex: "Yandex", bing: "Bing", tineye: "TinEye" };
  const MAPS = { openstreetmap: "OpenStreetMap", google_maps: "Google Maps", google_street_view: "Street View",
    mapillary: "Mapillary" };

  function el(tag, cls, text) {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text;
    return e;
  }
  function link(href, text) {
    const a = el("a", "link", text);
    a.href = href; a.target = "_blank"; a.rel = "noopener noreferrer";
    return a;
  }
  function fact(dl, label, value) {
    if (value == null || value === "") return;
    dl.append(el("dt", null, label));
    const dd = el("dd");
    if (value instanceof Node) dd.append(value); else dd.textContent = value;
    dl.append(dd);
  }

  // envoie un fichier OU une adresse d'image ; renvoie le JSON d'analyse (ou lève une erreur lisible)
  async function analyze({ file, url }) {
    const fd = new FormData();
    if (file) fd.append("file", file); else fd.append("url", url);
    const res = await fetch("/api/image", { method: "POST", body: fd });
    const d = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(typeof d.detail === "string" ? d.detail : `Erreur ${res.status}`);
    return d;
  }

  function render(d, { file, url }) {
    $("#img-result").hidden = false;
    const prev = $("#img-preview");
    const preview = url ? d.preview : file && URL.createObjectURL(file);
    if (preview) prev.src = preview;
    else prev.removeAttribute("src");
    prev.hidden = !preview;
    const dl = $("#img-facts");
    dl.replaceChildren();
    fact(dl, "Format", `${d.format || "?"} · ${d.width}×${d.height} · ${Math.round(d.bytes / 1024)} Ko`);
    for (const [k, v] of Object.entries(d.exif || {})) fact(dl, LABELS[k] || k, v);
    if (d.gps) {
      fact(dl, "GPS", `${d.gps.lat}, ${d.gps.lon}${d.gps.altitude_m != null ? ` · ${d.gps.altitude_m} m` : ""}`);
      fact(dl, "Adresse approx.", d.gps.address || "non trouvée");
      const links = el("span");
      Object.entries(d.gps.maps).forEach(([k, href], i) => { if (i) links.append(" · "); links.append(link(href, MAPS[k] || k)); });
      fact(dl, "Cartes", links);
    }
    fact(dl, "Empreinte (dHash)", d.dhash);
    fact(dl, "SHA-256", d.sha256);

    const map = $("#img-map");
    map.hidden = !d.gps;
    map.replaceChildren();
    if (d.gps) {
      const { lat, lon } = d.gps, k = 0.004;
      const frame = el("iframe");
      frame.title = "Position GPS de la photo";
      frame.src = `https://www.openstreetmap.org/export/embed.html?bbox=${lon - k},${lat - k},${lon + k},${lat + k}&layer=mapnik&marker=${lat},${lon}`;
      map.append(frame);
    }
    const box = $("#img-links");
    box.replaceChildren();
    Object.entries(d.reverse_search || d.reverse_search_upload || {}).forEach(([k, href]) => box.append(link(href, ENGINE[k] || k)));
    $("#img-notes").replaceChildren(...(d.notes || []).map((n) => el("li", null, n)));
  }

  // page /image seule : formulaire avec dépôt de fichier
  if ($("#img-form")) {
    let file = null;
    const pick = (f) => {
      if (!f || !f.type.startsWith("image/")) return;
      file = f;
      $("#drop-text").textContent = `${f.name} (${Math.round(f.size / 1024)} Ko)`;
      $("#img-url").value = "";
    };
    $("#img-file").addEventListener("change", (e) => pick(e.target.files[0]));
    const drop = $("#drop");
    ["dragover", "dragenter"].forEach((t) => drop.addEventListener(t, (e) => { e.preventDefault(); drop.classList.add("over"); }));
    ["dragleave", "drop"].forEach((t) => drop.addEventListener(t, (e) => { e.preventDefault(); drop.classList.remove("over"); }));
    drop.addEventListener("drop", (e) => pick(e.dataTransfer.files[0]));
    document.addEventListener("paste", (e) => { const f = [...e.clipboardData.files][0]; if (f) pick(f); });
    $("#img-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const url = $("#img-url").value.trim();
      if (!file && !url) return;
      $("#img-error").hidden = true;
      const btn = $("#img-go");
      btn.disabled = true;
      try {
        const src = url ? { url } : { file };
        render(await analyze(src), src);
      } catch (ex) {
        $("#img-error").textContent = ex.message; $("#img-error").hidden = false;
      } finally {
        btn.disabled = false;
      }
    });
  }
  return { analyze, render };
})();

"use strict";

// Analyse d'image (IMINT / GEOINT), partagée par la barre de recherche (index.html) et la page /image.
// Isolé dans une fonction : js/core.js définit aussi `$` et `el`.
window.imint = (() => {
  const $ = (s) => document.querySelector(s);
  const LABELS = {
    Make: "Fabricant", Model: "Appareil", LensModel: "Objectif", Software: "Logiciel",
    DateTimeOriginal: "Prise de vue", DateTime: "Modifiée le", OffsetTimeOriginal: "Fuseau", Artist: "Auteur",
    Copyright: "Copyright", ImageDescription: "Description", XPAuthor: "Auteur (Windows)", XPComment: "Commentaire",
    BodySerialNumber: "N° de série du boîtier", UserComment: "Commentaire (EXIF)",
  };
  const ENGINE = { google_lens: "Google Lens", yandex: "Yandex", bing: "Bing", tineye: "TinEye" };
  const MAPS = { openstreetmap: "OpenStreetMap", google_maps: "Google Maps", google_street_view: "Street View",
    mapillary: "Mapillary", esri_wayback: "Satellite historique (Esri Wayback)" };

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

  // section repliable « une fonction = une section », ajoutée dans #img-extra
  function section(title, open = false) {
    const det = el("details", "img-sec");
    det.open = open;
    det.append(el("summary", "img-sec-title", title));
    $("#img-extra").append(det);
    return det;
  }
  function factsOf(obj, labels = {}) {
    const dl = el("dl", "facts");
    for (const [k, v] of Object.entries(obj || {})) {
      if (k.startsWith("_") || v == null || v === "") continue;
      const text = Array.isArray(v) ? v.map((x) => (typeof x === "object" ? Object.values(x).join(" · ") : x)).join(" | ")
        : typeof v === "object" && v ? Object.entries(v).map(([a, b]) => `${a} : ${b}`).join(" · ") : v;
      fact(dl, labels[k] || k, String(text));
    }
    return dl;
  }
  function hint(text) { return el("p", "img-hint", text); }

  // XMP, IPTC, C2PA, marqueurs IA (lus localement, aucune requête)
  function renderMeta(m) {
    if (!m) return;
    const sec = section("Métadonnées étendues : XMP, IPTC, C2PA, marqueurs IA", true);
    const c = m.c2pa || {};
    sec.append(el("h3", "img-sub", "Manifeste C2PA (Content Credentials)"));
    if (!c.present) sec.append(el("p", null, "Aucun manifeste C2PA dans le fichier (cas le plus courant : il est supprimé à la republication)."));
    else {
      const s = c.signer || {};
      sec.append(factsOf({
        "État": c.error || "présent, signature NON vérifiée", "Générateur": c.generator, "Manifestes": c.manifests,
        "Signataire": [s.common_name, s.organization].filter(Boolean).join(" · ") || null,
        "Émetteur du certificat": s.issuer, "Validité": s.valid_from ? `${s.valid_from} → ${s.valid_until}` : null,
        "Algorithme": s.algorithm, "Horodatage": s.timestamped ? "présent (non vérifié)" : null,
        "Ingrédients": c.ingredients || null,
      }));
      if (c.actions?.length) {
        const ul = el("ul", "img-list");
        c.actions.forEach((a) => ul.append(el("li", null, [a.action, a.software, a.source, a.when].filter(Boolean).join(" · "))));
        sec.append(ul);
      }
      const p = el("p", "img-hint");
      p.append("Vérification complète de la signature : ", link("https://contentcredentials.org/verify", "contentcredentials.org/verify"));
      sec.append(p);
    }
    sec.append(el("h3", "img-sub", "Marqueurs d'IA générative"));
    if (!m.ai_markers?.length) sec.append(el("p", null, "Aucun marqueur déclaratif trouvé (cela ne prouve pas que l'image est authentique)."));
    else {
      const ul = el("ul", "img-list");
      m.ai_markers.forEach((x) => ul.append(el("li", null, `${x.where} : ${x.what}${x.value ? ` (${x.value.slice(0, 160)})` : ""}`)));
      sec.append(ul);
    }
    const xmp = Object.entries(m.xmp || {}).filter(([k]) => !k.startsWith("_"));
    if (xmp.length) { sec.append(el("h3", "img-sub", "XMP")); sec.append(factsOf(Object.fromEntries(xmp))); }
    if (m.xmp?._error) sec.append(el("p", null, m.xmp._error));
    if (Object.keys(m.iptc || {}).length) { sec.append(el("h3", "img-sub", "IPTC")); sec.append(factsOf(m.iptc)); }
    sec.append(hint(m.note));
  }

  async function postJSON(path, body) {
    const res = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    const d = await res.json().catch(() => ({}));
    if (!res.ok) {
      const msg = typeof d.detail === "string" ? d.detail : Array.isArray(d.detail) ? "valeurs invalides" : `Erreur ${res.status}`;
      throw new Error(msg);
    }
    return d;
  }
  function input(label, attrs) {
    const lab = el("label", "img-field");
    lab.append(el("span", null, label));
    const i = el("input", "field");
    Object.assign(i, attrs);
    lab.append(i);
    return [lab, i];
  }
  // « 2024:06:21 13:51:30 » -> « 2024-06-21T13:51 » (valeur d'un champ datetime-local)
  function exifToLocal(v) {
    const m = /^(\d{4})[:-](\d{2})[:-](\d{2})[ T](\d{2}):(\d{2})/.exec(v || "");
    return m ? `${m[1]}-${m[2]}-${m[3]}T${m[4]}:${m[5]}` : "";
  }

  // champs lieu + heure préremplis depuis l'analyse ; onSubmit(body) reçoit {lat, lon, when, offset}
  function momentForm(d, label, onSubmit) {
    const cap = d.capture || {};
    let whenValue = exifToLocal(cap.local), offValue = cap.offset || "";
    if (!cap.offset && cap.utc) { whenValue = exifToLocal(cap.utc); offValue = "+00:00"; }
    const form = el("form", "img-actions");
    const [l1, lat] = input("Latitude", { type: "number", step: "any", min: -90, max: 90, required: true, value: d.gps?.lat ?? "" });
    const [l2, lon] = input("Longitude", { type: "number", step: "any", min: -180, max: 180, required: true, value: d.gps?.lon ?? "" });
    const [l3, when] = input("Date et heure locales", { type: "datetime-local", required: true, value: whenValue });
    const [l4, off] = input("Décalage UTC", { type: "text", placeholder: "+02:00", pattern: "[+\\-]\\d{2}:\\d{2}", required: true,
      value: offValue, size: 6 });
    const go = el("button", "btn", label);
    go.type = "submit";
    const err = el("p", "error");
    err.hidden = true;
    form.append(l1, l2, l3, l4, go);
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      err.hidden = true;
      go.disabled = true;
      try {
        await onSubmit({ lat: +lat.value, lon: +lon.value, when: when.value, offset: off.value.trim() });
      } catch (ex) { err.textContent = ex.message; err.hidden = false; }
      finally { go.disabled = false; }
    });
    return { form, err };
  }

  function sunFacts(s) {
    const dl = el("dl", "facts");
    fact(dl, "Instant (UTC)", s.utc);
    fact(dl, "Azimut du soleil", `${s.azimuth}° (${s.compass})`);
    fact(dl, "Élévation", `${s.elevation}°${s.daylight ? "" : " : nuit ou crépuscule"}`);
    if (s.shadow_azimuth != null) {
      fact(dl, "Direction des ombres", `${s.shadow_azimuth}° (${s.shadow_compass})`);
      fact(dl, "Longueur d'ombre", `${s.shadow_ratio} m pour 1 m de hauteur`);
    }
    return dl;
  }
  function sunCourse(s) {
    const det = el("details", "img-course");
    det.append(el("summary", null, "Course du soleil sur la journée (heure locale)"));
    const ul = el("ul", "img-list");
    (s.course || []).forEach((r) => ul.append(el("li", null,
      `${r.local} · azimut ${r.azimuth}° · élévation ${r.elevation}°${r.shadow_ratio != null ? ` · ombre ×${r.shadow_ratio}` : ""}`)));
    det.append(ul);
    return det;
  }

  // position du soleil : calculée à l'analyse si l'heure UTC est connue, sinon sur hypothèse saisie
  function renderSun(d) {
    const sec = section("Position du soleil (chronolocalisation)", !!d.sun);
    const cap = d.capture || {};
    const info = el("dl", "facts");
    fact(info, "Heure EXIF (locale)", cap.local);
    fact(info, "Fuseau", cap.offset || (cap.local ? "inconnu" : null));
    fact(info, "Heure UTC", cap.utc ? `${cap.utc} (${cap.source})` : null);
    sec.append(info);
    const out = el("div");
    if (d.sun) out.append(sunFacts(d.sun), sunCourse(d.sun));
    else sec.append(el("p", null, d.gps ? "Heure UTC inconnue (pas de fuseau ni d'heure GPS) : saisissez une hypothèse ci-dessous."
      : "Pas de position GPS : saisissez un lieu et une heure supposés pour comparer avec les ombres de la photo."));
    const { form, err } = momentForm(d, "Calculer", async (body) => {
      const s = await postJSON("/api/image/sun", body);
      out.replaceChildren(sunFacts(s), sunCourse(s));
    });
    sec.append(out, form, err, hint(d.sun?.note || "Calcul astronomique local (aucune requête) : un indice à comparer avec les ombres, pas une preuve de l'heure."));
  }

  // ELA, tables de quantification, vignette EXIF : des INDICES, jamais un verdict
  function renderForensics(f) {
    if (!f) return;
    const sec = section("Indices de retouche : ELA, quantification JPEG, vignette EXIF");
    sec.append(el("p", "img-warn", "Indices seulement, jamais un verdict : " + f.note));
    sec.append(el("h3", "img-sub", "Analyse du niveau d'erreur (ELA)"));
    if (!f.ela) sec.append(el("p", null, "Non calculée (image trop grande ou illisible)."));
    else {
      const img = el("img", "img-ela");
      img.src = f.ela.image;
      img.alt = "Carte ELA : écarts de recompression amplifiés";
      const dl = el("dl", "facts");
      fact(dl, "Recompression", `JPEG qualité ${f.ela.quality}${f.ela.jpeg_source ? "" : " (fichier source non JPEG : peu significatif)"}`);
      fact(dl, "Écart max / moyen", `${f.ela.max_error} / ${f.ela.mean_error}`);
      sec.append(img, dl, hint(f.ela.note));
    }
    sec.append(el("h3", "img-sub", "Tables de quantification JPEG"));
    const q = f.quantization;
    if (!q) sec.append(el("p", null, "Sans objet (image non JPEG)."));
    else {
      const dl = el("dl", "facts");
      fact(dl, "Qualité estimée", q.estimated_quality != null ? `≈ ${q.estimated_quality}` : "?");
      fact(dl, "Tables standard libjpeg", q.standard == null ? "?" : q.standard ? "oui" : "non");
      fact(dl, "Nombre de tables", q.tables);
      const raw = el("details", "img-course");
      raw.append(el("summary", null, "Valeurs brutes"));
      Object.entries(q.values || {}).forEach(([k, v]) => raw.append(el("pre", "img-pre", `table ${k} : ${v.join(" ")}`)));
      sec.append(dl, raw);
      if (q.note) sec.append(hint(q.note));
    }
    sec.append(el("h3", "img-sub", "Vignette EXIF"));
    const t = f.thumbnail;
    if (!t) sec.append(el("p", null, "Pas de vignette EXIF."));
    else if (!t.readable) sec.append(el("p", null, "Vignette présente mais illisible."));
    else {
      const img = el("img", "img-ela");
      img.src = t.image;
      img.alt = "Vignette EXIF incorporée au fichier";
      const dl = el("dl", "facts");
      fact(dl, "Taille", `${t.width}×${t.height}`);
      fact(dl, "Écart avec l'image", `${t.distance} bits sur 64${t.ratio_differs ? " · proportions différentes" : ""}`);
      fact(dl, "Correspond", t.differs ? "non (à examiner)" : "oui");
      sec.append(img, dl, hint(t.note));
    }
  }

  // météo historique Open-Meteo : requête externe seulement sur clic
  function renderWeather(d) {
    const sec = section("Météo historique au lieu et à l'heure de la photo");
    sec.append(el("p", null, "Sur demande uniquement : les coordonnées et la date (jamais l'image) sont envoyées à Open-Meteo."));
    const out = el("div");
    const { form, err } = momentForm(d, "Obtenir la météo", async (body) => {
      const w = await postJSON("/api/image/weather", body);
      if (w.error) throw new Error(w.error);
      const dl = el("dl", "facts");
      fact(dl, "Heure retenue (UTC)", w.hour_utc);
      fact(dl, "Temps", w.weather);
      fact(dl, "Température", w.temperature_c != null ? `${w.temperature_c} °C` : null);
      fact(dl, "Nuages", w.cloud_cover_pct != null ? `${w.cloud_cover_pct} %` : null);
      fact(dl, "Précipitations", w.precipitation_mm != null ? `${w.precipitation_mm} mm${w.snowfall_cm ? ` (neige ${w.snowfall_cm} cm)` : ""}` : null);
      fact(dl, "Humidité", w.humidity_pct != null ? `${w.humidity_pct} %` : null);
      fact(dl, "Vent", w.wind_kmh != null ? `${w.wind_kmh} km/h${w.wind_direction_deg != null ? `, venant de ${w.wind_direction_deg}°` : ""}` : null);
      const day = w.day_utc || {};
      fact(dl, `Journée UTC du ${day.date}`, day.tmin_c != null ? `${day.tmin_c} à ${day.tmax_c} °C · ${day.precipitation_mm} mm` : null);
      fact(dl, "Point de grille", w.grid ? `${w.grid.lat}, ${w.grid.lon} · ${w.grid.elevation_m} m` : null);
      out.replaceChildren(dl, hint(w.note));
    });
    sec.append(form, err, out);
  }

  function select(label, options, value) {
    const lab = el("label", "img-field");
    lab.append(el("span", null, label));
    const sel = el("select", "field");
    options.forEach(([v, t]) => { const o = el("option", null, t); o.value = v; sel.append(o); });
    sel.value = value;
    lab.append(sel);
    return [lab, sel];
  }

  // Wikipedia / Commons autour du point : requête externe seulement sur clic
  function renderNearby(d) {
    const sec = section("Photos et articles de référence autour du lieu (Wikipedia, Commons)");
    sec.append(el("p", null, "Sur demande uniquement. Les coordonnées et le contact sont envoyés à Wikimedia."));
    const form = el("form", "img-actions");
    const [l1, lat] = input("Latitude", { type: "number", step: "any", min: -90, max: 90, required: true, value: d.gps?.lat ?? "" });
    const [l2, lon] = input("Longitude", { type: "number", step: "any", min: -180, max: 180, required: true, value: d.gps?.lon ?? "" });
    const [l3, radius] = select("Rayon", [["100", "100 m"], ["500", "500 m"], ["1000", "1 km"], ["5000", "5 km"], ["10000", "10 km"]], "1000");
    const [l4, lang] = select("Wikipedia", [["fr", "français"], ["en", "anglais"]], "fr");
    const go = el("button", "btn", "Chercher autour");
    go.type = "submit";
    form.append(l1, l2, l3, l4, go);
    const err = el("p", "error");
    err.hidden = true;
    const out = el("div");
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      err.hidden = true;
      go.disabled = true;
      try {
        const r = await postJSON("/api/image/nearby", { lat: +lat.value, lon: +lon.value, radius: +radius.value, lang: lang.value });
        if (r.action === "login_required") {
          const a = el("a", "link", "Mes comptes");
          a.href = r.url;
          err.replaceChildren(r.error, " ", a);
          err.hidden = false;
          out.replaceChildren();
          return;
        }
        const nodes = [el("h3", "img-sub", `Articles Wikipedia (${r.articles.length})`)];
        if (r.articles_error) nodes.push(el("p", null, r.articles_error));
        const ul = el("ul", "img-list");
        r.articles.forEach((a) => { const li = el("li"); li.append(link(a.url, a.title), ` · ${a.distance_m} m`); ul.append(li); });
        nodes.push(ul, el("h3", "img-sub", `Photos Wikimedia Commons (${r.photos.length})`));
        if (r.photos_error) nodes.push(el("p", null, r.photos_error));
        const grid = el("div", "img-thumbs");
        const thumbs = [];
        r.photos.forEach((p) => {
          const a = link(p.page, "");
          if (p.thumb) {
            thumbs.push(() => {
              const img = new Image(120, 90);
              img.alt = "";
              img.loading = "lazy";
              img.referrerPolicy = "no-referrer";
              img.src = p.thumb;
              a.prepend(img);
            });
          }
          a.append(el("span", null, p.title));
          grid.append(a);
        });
        if (thumbs.length) {
          const show = el("button", "btn small", "Afficher les photos Wikimedia");
          show.type = "button";
          show.addEventListener("click", () => {
            thumbs.forEach((load) => load());
            show.disabled = true;
          }, { once: true });
          nodes.push(show);
        }
        nodes.push(grid, hint(r.note));
        out.replaceChildren(...nodes);
      } catch (ex) { err.textContent = ex.message; err.hidden = false; }
      finally { go.disabled = false; }
    });
    sec.append(form, err, out);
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

  function clear() {
    $("#img-result").hidden = true;
    const preview = $("#img-preview");
    if (preview.src.startsWith("blob:")) URL.revokeObjectURL(preview.src);
    preview.removeAttribute("src");
    for (const id of ["img-facts", "img-extra"]) $(`#${id}`)?.replaceChildren();
  }

  function render(d, { file, url }) {
    $("#img-result").hidden = false;
    $("#img-tools").href = `/outils#${new URLSearchParams({ type: "image", q: url || "" })}`;
    const prev = $("#img-preview");
    if (prev.src.startsWith("blob:")) URL.revokeObjectURL(prev.src);
    const preview = url ? d.preview : file && URL.createObjectURL(file);
    if (preview) prev.src = preview;
    else prev.removeAttribute("src");
    prev.hidden = !preview;
    const dl = $("#img-facts");
    dl.replaceChildren();
    fact(dl, "Format", `${d.format || "?"} · ${d.width}×${d.height} · ${Math.round(d.bytes / 1024)} Ko`);
    if (d.similarity) {
      fact(dl, "Image analysée dans la session", `n° ${d.similarity.number}`);
      for (const match of d.similarity.related) {
        fact(dl, "Indice de similarité", `Recadrage ou annotation possible entre cette image et l’image n° ${match.image} · score de concordance ${match.score}/100`);
      }
    }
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
      const button = el("button", "btn small", "Charger la carte");
      button.type = "button";
      button.title = "Transmet les coordonnées à OpenStreetMap";
      button.addEventListener("click", () => {
        const frame = el("iframe");
        frame.title = "Position GPS de la photo";
        frame.width = "600";
        frame.height = "300";
        frame.referrerPolicy = "no-referrer";
        frame.src = `https://www.openstreetmap.org/export/embed.html?bbox=${lon - k},${lat - k},${lon + k},${lat + k}&layer=mapnik&marker=${lat},${lon}`;
        button.replaceWith(frame);
      }, { once: true });
      map.append(button);
    }
    const box = $("#img-links");
    box.replaceChildren();
    Object.entries(d.reverse_search || d.reverse_search_upload || {}).forEach(([k, href]) => box.append(link(href, ENGINE[k] || k)));
    $("#img-notes").replaceChildren(...(d.notes || []).map((n) => el("li", null, n)));
    const extra = $("#img-extra");
    if (extra) {
      extra.replaceChildren();
      renderSun(d);
      renderWeather(d);
      renderNearby(d);
      renderMeta(d.meta);
      renderForensics(d.forensics);
    }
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
      clear();
      if (!file && !url) {
        $("#img-error").textContent = "Choisissez un fichier image ou collez son adresse.";
        $("#img-error").hidden = false;
        return;
      }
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
  return { analyze, clear, render };
})();

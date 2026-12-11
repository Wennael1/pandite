"use strict";

// ---------- graphe des pivots ----------
// Plus large que haut (ellipse) pour que les libellés tiennent à gauche et à droite.
const G = { CX: 500, CY: 280, SX: 1.45 };
const gpos = (a, r) => [G.CX + Math.cos(a) * r * G.SX, G.CY + Math.sin(a) * r];

function svg(tag, attrs, parent) {
  const e = document.createElementNS(SVG_NS, tag);
  for (const [k, v] of Object.entries(attrs || {})) e.setAttribute(k, v);
  if (parent) parent.append(e);
  return e;
}
function trunc(s, n) { return s.length > n ? s.slice(0, n - 1) + "…" : s; }

// nœud d'un compte : logo du site (ou initiale), anneau de confiance, libellé.
// opts.icon(domaine) -> adresse du logo ou null ; opts.maybe(r) -> trait pointillé (compte possible)
function drawAccountNode(parent, r, x, y, angle, showLabel, opts) {
  const maybe = opts.maybe(r);
  const name = `${r.platform} (${r.module})${r.confirmation ? " · " + r.confirmation : ""}`;
  const confidence = maybe ? "maybe" : r.confirmation === "probable" ? "probable" : "";
  const node = svg("g", { class: `g-node ${confidence}` }, parent);
  if (opts.onSelect) {
    node.setAttribute("role", "button");
    node.setAttribute("aria-label", name);
    node.setAttribute("tabindex", "0");
    node.addEventListener("click", () => opts.onSelect(r));
    node.addEventListener("keydown", (event) => {
      if (event.key !== "Enter" && event.key !== " ") return;
      event.preventDefault();
      opts.onSelect(r);
    });
  }
  svg("circle", { class: "g-ring", cx: x, cy: y, r: 23 }, node);
  svg("circle", { class: "g-dot", cx: x, cy: y, r: 18 }, node);
  const d = domainOf(r);
  const initial = () => {
    const t = svg("text", { class: "g-initial", x, y: y + 6, "text-anchor": "middle" }, node);
    t.textContent = r.platform.replace(/^(www\.|dns )/i, "").charAt(0).toUpperCase();
  };
  const href = d && iconState[d] !== "fail" ? opts.icon(d) : null;
  if (href) {
    const img = svg("image", { href, x: x - 11, y: y - 11, width: 22, height: 22 }, node);
    img.addEventListener("error", () => { iconState[d] = "fail"; img.remove(); initial(); });
  } else initial();
  svg("title", {}, node).textContent = name;
  if (showLabel) {
    const right = Math.cos(angle) >= 0;
    const t = svg("text", { class: "g-label", x: x + (right ? 30 : -30), y: y + 5, "text-anchor": right ? "start" : "end" }, node);
    t.textContent = trunc(r.platform, 16);
  }
}

// libellé court d'un pivot : « pseudo jdupont (début…) » -> « jdupont »
function pivotLabel(via) {
  return via.replace(/^\s*\w+\s+/, "").replace(/\s*\(.*$/, "").trim() || via;
}

// graphe de la recherche affichée. Pendant la recherche, il se remplit en direct (les comptes
// non encore recoupés en pointillé), puis affiche les confirmés et probables par défaut.
function renderGraph() {
  const withPossible = state.showPossible || !state.done;
  const accounts = state.shown.filter((r) => ["confirmed", "probable", "possible"].includes(bucket(r)));
  const found = accounts.filter((r) => withPossible || bucket(r) !== "possible");
  // rien à relier : pas de graphe (domaine, téléphone… ou recherche finie sans compte)
  $("#graph-panel").hidden = !accounts.length && (state.done || ["domain", "ip", "phone", "name", "company", "aircraft"].includes(state.query?.type));
  drawGraph($("#graph"), found, state.query ? state.query.value : "", {
    icon: iconUrl,
    onSelect: focusCard,
    maybe: (r) => bucket(r) === "possible",
    empty: state.done ? "Aucun compte confirmé ou probable" : "En attente des résultats…",
  });
}

// graphe de PIVOT : centre = cible, puis les pseudos relancés, puis les comptes de chacun.
// Montre comment l'enquête a rebondi (c'est là son intérêt, pas une simple étoile). Sert aussi au rapport.
function drawGraph(g, found, label, opts) {
  g.replaceChildren();
  const TAU = Math.PI * 2;

  // regroupe par pivot : via -> comptes ; sans via = rattaché direct à la cible
  const direct = [], hubs = new Map();
  for (const r of found) {
    const v = (r.via || "").trim();
    if (v) (hubs.get(v) || hubs.set(v, []).get(v)).push(r);
    else direct.push(r);
  }

  const edges = svg("g", {}, g);
  const nodes = svg("g", {}, g);
  const hasPivots = hubs.size > 0;
  const showLabels = found.length <= 28;

  // items de 1er niveau avec un poids angulaire (un hub occupe un secteur proportionnel à ses comptes)
  const top = [
    ...direct.map((r) => ({ kind: "acct", r, weight: 1 })),
    ...[...hubs].map(([via, rs]) => ({ kind: "hub", via, rs, weight: Math.max(1.5, rs.length) })),
  ];
  const totalW = top.reduce((s, t) => s + t.weight, 0) || 1;
  const rLeaf = hasPivots ? 110 : 190; // comptes directs
  const rHub = 110;                     // pseudos relancés
  const rChild = 225;                   // comptes sous un pivot

  let acc = 0;
  for (const t of top) {
    const a0 = (acc / totalW) * TAU - Math.PI / 2;
    const a1 = ((acc + t.weight) / totalW) * TAU - Math.PI / 2;
    const aMid = (a0 + a1) / 2;
    acc += t.weight;

    if (t.kind === "acct") {
      const [x, y] = gpos(aMid, rLeaf);
      svg("line", { class: "g-edge", x1: G.CX, y1: G.CY, x2: x, y2: y }, edges);
      drawAccountNode(nodes, t.r, x, y, aMid, showLabels, opts);
    } else {
      const [hx, hy] = gpos(aMid, rHub);
      svg("line", { class: "g-edge pivot", x1: G.CX, y1: G.CY, x2: hx, y2: hy }, edges);
      const hub = svg("g", { class: "g-hub" }, nodes);
      svg("circle", { cx: hx, cy: hy, r: 8 }, hub);
      svg("title", {}, hub).textContent = `Pivot : ${t.via} — ${t.rs.length} compte(s)`;
      const hr = Math.cos(aMid) >= 0;
      const ht = svg("text", { x: hx + (hr ? 16 : -16), y: hy - 12, "text-anchor": hr ? "start" : "end" }, hub);
      ht.textContent = trunc(pivotLabel(t.via), 18);
      const rs = t.rs, pad = (a1 - a0) * 0.12;
      rs.forEach((r, i) => {
        const aa = rs.length === 1 ? aMid : a0 + pad + (a1 - a0 - 2 * pad) * (i / (rs.length - 1));
        const [cx, cy] = gpos(aa, rChild);
        svg("line", { class: "g-edge", x1: hx, y1: hy, x2: cx, y2: cy }, edges);
        drawAccountNode(nodes, r, cx, cy, aa, showLabels && rs.length <= 12, opts);
      });
    }
  }

  const center = svg("g", { class: "g-center" }, g);
  svg("circle", { cx: G.CX, cy: G.CY, r: 56 }, center);
  const t = svg("text", { x: G.CX, y: G.CY + 6, "text-anchor": "middle" }, center);
  t.textContent = trunc(label, 14);
  svg("title", {}, center).textContent = label;

  if (!found.length && opts.empty) {
    const e = svg("text", { class: "g-empty", x: G.CX, y: G.CY + 100, "text-anchor": "middle" }, g);
    e.textContent = opts.empty;
  }
}

function focusCard(r) {
  if (!matchesText(r)) {
    state.text = "";
    $("#filter").value = "";
  }
  activateTab(tabForResult(r));
  const card = document.getElementById(cardId(r));
  if (!card) return;
  card.focus({ preventScroll: true });
  card.scrollIntoView({ block: "center" });
}

// Un indice au centre, une fiche consultable par cible. La liste donne toutes les fiches liées.
function drawDossierSignal(diagram, label, nodes, open, compact) {
  const centerY = compact ? 28 : nodes.length * 30 + 6;
  const x = compact ? 42 : 340;
  const firstY = compact ? 90 : 36;
  diagram.setAttribute("viewBox", `0 0 ${compact ? 342 : 640} ${firstY + (nodes.length - 1) * 60 + 36}`);
  if (compact) svg("line", { x1: 22, y1: centerY, x2: 22, y2: firstY + (nodes.length - 1) * 60 }, diagram);
  nodes.forEach(({ label, entryLabel, href, level }, i) => {
    const y = firstY + i * 60;
    const cls = LEVEL_CLASS(level);
    const visibleLabel = trunc(label, 34);
    const caption = trunc(`${entryLabel} · ${CONFIDENCE[cls]}`, 38);
    svg("line", { x1: compact ? 22 : 288, y1: compact ? y : centerY, x2: x, y2: y, class: cls }, diagram);
    const link = svg("a", { href, tabindex: "0", "aria-description": `${label} · ${entryLabel} · ${level}` }, diagram);
    link.addEventListener("click", open);
    svg("rect", { x, y: y - 25, width: 290, height: 50, rx: 6, class: cls }, link);
    svg("text", { x: x + 12, y: y - 4 }, link).textContent = visibleLabel;
    svg("text", { x: x + 12, y: y + 15, class: "dossier-graph-caption" }, link).textContent = caption;
  });
  svg("rect", { x: 10, y: centerY - 23, width: 278, height: 46, rx: 6 }, diagram);
  svg("text", { x: 22, y: centerY + 5 }, diagram).textContent = trunc(label, 34);
}

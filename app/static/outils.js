"use strict";

(() => {
  const controls = document.getElementById("tools-controls");
  const filter = document.getElementById("tools-filter");
  const anchors = document.getElementById("tools-anchors");
  const sections = document.getElementById("tools-categories");
  const status = document.getElementById("tools-status");

  function element(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text) node.textContent = text;
    return node;
  }

  const DEAD_LABELS = { "mort": "lien mort", "parqué": "domaine parqué ou à vendre" };

  const normalize =(text) => text.toLocaleLowerCase("fr").normalize("NFD").replace(/\p{M}/gu, "");

  function addCategory(category) {
    const anchor = element("a", "btn small", category.title);
    anchor.href = `#${category.id}`;
    anchors.append(anchor);

    const section = element("section", "acc-card tools-category");
    section.id = category.id;
    const list = element("ul", "tools-list");
    const rows = category.tools.map((tool) => {
      const row = element("li", "tool-row");
      const link = element("a", "tool-name", tool.name);
      link.href = tool.url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      const details = element("span", "muted", tool.use);
      if (tool.group) details.prepend(element("span", "tool-group", tool.group + " · "));
      row.append(link, details, element("span", "tool-access", tool.access));
      // marquage écrit par scripts/check_tools.py --apply : le lien reste lisible mais n’est plus ouvert
      const dead = DEAD_LABELS[tool.status];
      if (dead) {
        row.classList.add("tool-dead");
        link.removeAttribute("href");
        link.setAttribute("aria-disabled", "true");
        details.append(element("span", "tool-warning",
          ` · ${dead}${tool.checked_at ? ` (contrôle du ${tool.checked_at})` : ""}`));
      }
      list.append(row);
      const search = normalize([category.title, tool.name, tool.group, tool.use, tool.access, tool.url].join(" "));
      return { row, search };
    });
    section.append(element("h2", null, category.title), list);
    sections.append(section);
    return { anchor, section, rows };
  }

  async function loadTools() {
    status.textContent = "Chargement des outils…";
    try {
      const response = await fetch("/api/tools");
      if (!response.ok) throw new Error();
      const { categories } = await response.json();
      const catalog = categories.map(addCategory);
      controls.hidden = false;
      status.textContent = "";

      filter.addEventListener("input", () => {
        const words = normalize(filter.value.trim()).split(/\s+/);
        for (const { anchor, section, rows } of catalog) {
          for (const { row, search } of rows) {
            row.hidden = !words.every((word) => search.includes(word));
          }
          anchor.hidden = section.hidden = rows.every(({ row }) => row.hidden);
        }
        status.textContent = catalog.every(({ section }) => section.hidden) ? "Aucun outil trouvé." : "";
      });

      // Les ancres n’existent pas avant le chargement du catalogue.
      catalog.find(({ anchor }) => anchor.hash === location.hash)?.section.scrollIntoView();
    } catch {
      status.textContent = "Impossible de charger la boîte à outils.";
    }
  }

  loadTools();
})();

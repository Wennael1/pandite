"use strict";

(() => {
  const controls = document.getElementById("tools-controls");
  const filter = document.getElementById("tools-filter");
  const categoryFilter = document.getElementById("tools-category");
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
  const CATEGORY_BY_TYPE = {
    username: "pseudo", email: "email", phone: "telephone", name: "nom",
    domain: "domaine", ip: "domaine", image: "image", company: "entreprises",
  };
  // Formats utilisés par les recherches passives et inversées de PANDITE.
  const URL_TEMPLATES = {
    domain: {
      "https://crt.sh/": "https://crt.sh/?q=%25.{q}",
      "https://urlscan.io/search/": "https://urlscan.io/search/#page.domain%3A{q}",
    },
    ip: {
      "https://internetdb.shodan.io/": "https://internetdb.shodan.io/{q}",
      "https://viz.greynoise.io/": "https://viz.greynoise.io/ip/{q}",
      "https://urlscan.io/search/": "https://urlscan.io/search/#page.ip%3A{q}",
    },
    company: {
      "https://annuaire-entreprises.data.gouv.fr/": "https://annuaire-entreprises.data.gouv.fr/rechercher?terme={q}",
    },
    image: {
      "https://lens.google.com/": "https://lens.google.com/uploadbyurl?url={q}",
      "https://yandex.com/images/": "https://yandex.com/images/search?rpt=imageview&url={q}",
      "https://www.bing.com/visualsearch": "https://www.bing.com/images/search?view=detailv2&iss=sbi&q=imgurl:{q}",
      "https://tineye.com/": "https://tineye.com/search?url={q}",
    },
  };
  // Le fragment conserve la cible dans le navigateur jusqu'au clic sur un outil.
  const params = new URLSearchParams(location.hash.slice(1));
  const type = params.get("type");
  const value = params.get("q") || "";

  const normalize =(text) => text.toLocaleLowerCase("fr").normalize("NFD").replace(/\p{M}/gu, "");

  function addCategory(category) {
    const option = element("option", null, category.title);
    option.value = category.id;
    categoryFilter.append(option);
    const anchor = element("a", "btn small", category.title);
    anchor.href = `#${category.id}`;
    anchors.append(anchor);

    const section = element("section", "acc-card tools-category");
    section.id = category.id;
    const list = element("ul", "tools-list");
    const rows = category.tools.map((tool) => {
      const row = element("li", "tool-row");
      const link = element("a", "tool-name", tool.name);
      const template = category.id === CATEGORY_BY_TYPE[type] && URL_TEMPLATES[type]?.[tool.url];
      link.href = value && template ? template.replaceAll("{q}", encodeURIComponent(value)) : tool.url;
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
      if (value && template && !dead) details.append(element("span", "tool-group", " · Transmet la cible au clic"));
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
      categoryFilter.value = CATEGORY_BY_TYPE[type] || "";
      const target = document.getElementById("tools-target");
      target.hidden = !value || !categoryFilter.value;
      target.textContent = value ? `Cible préremplie : ${value}` : "";
      controls.hidden = false;
      status.textContent = "";

      function applyFilters() {
        const words = normalize(filter.value.trim()).split(/\s+/);
        for (const { anchor, section, rows } of catalog) {
          for (const { row, search } of rows) {
            row.hidden = !words.every((word) => search.includes(word));
          }
          anchor.hidden = section.hidden = (!!categoryFilter.value && section.id !== categoryFilter.value)
            || rows.every(({ row }) => row.hidden);
        }
        status.textContent = catalog.every(({ section }) => section.hidden) ? "Aucun outil trouvé." : "";
      }
      filter.addEventListener("input", applyFilters);
      categoryFilter.addEventListener("change", applyFilters);
      applyFilters();

      // Les ancres n’existent pas avant le chargement du catalogue.
      catalog.find(({ anchor }) => anchor.hash === location.hash)?.section.scrollIntoView();
    } catch {
      status.textContent = "Impossible de charger la boîte à outils.";
    }
  }

  loadTools();
})();

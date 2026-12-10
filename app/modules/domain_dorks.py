"""Domaine : liens vers les pages et mentions publiques indexées."""
from __future__ import annotations

from urllib.parse import quote_plus

import httpx

from app.core.models import InputType, Query, Result
from app.core.registry import module


DOMAIN_DORKS = (
    ("Moteurs", "Pages indexées", "site:{domain}"),
    ("Moteurs", "Sous-domaines indexés (hors www)", "site:*.{domain} -site:www.{domain}"),
    ("Mentions", "Mentions hors du site", "{phrase} -site:{domain}"),
    ("Mentions", "Mentions sur GitHub", "site:github.com {phrase}"),
    ("Documents", "PDF publics", "site:{domain} filetype:pdf"),
    ("Documents", "Word / Excel / PowerPoint publics",
     "site:{domain} (filetype:doc OR filetype:docx OR filetype:xls OR filetype:xlsx OR filetype:ppt OR filetype:pptx)"),
)


def links(domain: str) -> list[tuple[str, str, str]]:
    """(catégorie, libellé, url)."""
    phrase = f'"{domain}"'
    pages = quote_plus(DOMAIN_DORKS[0][2].format(domain=domain))
    out = [
        ("Moteurs", "Pages indexées (Bing)", f"https://www.bing.com/search?q={pages}"),
        ("Moteurs", "Pages indexées (DuckDuckGo)", f"https://duckduckgo.com/?q={pages}"),
    ]
    for category, label, template in DOMAIN_DORKS:
        expression = quote_plus(template.format(domain=domain, phrase=phrase))
        label = "Pages indexées (Google)" if label == "Pages indexées" else label
        out.append((category, label, f"https://www.google.com/search?q={expression}"))
    return out


@module(name="domain_dorks", inputs={InputType.DOMAIN}, timeout=5,
        description="Domaine : liens vers les pages et mentions publiques indexées")
async def run(query: Query, client: httpx.AsyncClient) -> list[Result]:
    return [
        Result(module="domain_dorks", platform=label, exists=None, url=url, category="link",
               data={"kind": "search_link", "category": cat})
        for cat, label, url in links(query.value)
    ]

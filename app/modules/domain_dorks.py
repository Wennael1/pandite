"""Domaine : liens de dorks à ouvrir soi-même (Google, Bing, DuckDuckGo, GitHub). Aucune requête envoyée.

Ce sont des recherches dans l'index public des moteurs : fichiers exposés (env, log, sql, bak),
pages d'administration indexées, listes de répertoires, documents, mentions sur GitHub et Pastebin.
"""
from __future__ import annotations

from urllib.parse import quote_plus

import httpx

from app.core.models import InputType, Query, Result
from app.core.registry import module


def google(q: str) -> str:
    return f"https://www.google.com/search?q={quote_plus(q)}"


def bing(q: str) -> str:
    return f"https://www.bing.com/search?q={quote_plus(q)}"


def ddg(q: str) -> str:
    return f"https://duckduckgo.com/?q={quote_plus(q)}"


def links(domain: str) -> list[tuple[str, str, str]]:
    """(catégorie, libellé, url)."""
    d = domain
    files = f"site:{d} (ext:env OR ext:log OR ext:sql OR ext:bak OR ext:old OR ext:conf OR ext:ini)"
    out = [
        ("Moteurs", "Pages indexées (Google)", google(f"site:{d}")),
        ("Moteurs", "Pages indexées (Bing)", bing(f"site:{d}")),
        ("Moteurs", "Pages indexées (DuckDuckGo)", ddg(f"site:{d}")),
        ("Moteurs", "Sous-domaines indexés (hors www)", google(f"site:*.{d} -site:www.{d}")),
        ("Fichiers exposés", "Fichiers env / log / sql / bak (Google)", google(files)),
        ("Fichiers exposés", "Fichiers env / log / sql / bak (Bing)",
         bing(f"site:{d} (filetype:env OR filetype:log OR filetype:sql OR filetype:bak)")),
        ("Fichiers exposés", "Listes de répertoires (index of)", google(f'site:{d} intitle:"index of"')),
        ("Fichiers exposés", "Messages d'erreur / debug", google(f'site:{d} ("sql syntax" OR "stack trace" OR "Warning: " OR "Traceback")')),
        ("Administration", "Pages admin / login indexées", google(f"site:{d} (inurl:admin OR inurl:login OR inurl:dashboard)")),
        ("Administration", "Pages admin (DuckDuckGo)", ddg(f"site:{d} inurl:admin")),
        ("Documents", "PDF", google(f"site:{d} filetype:pdf")),
        ("Documents", "Word / Excel / PowerPoint",
         google(f"site:{d} (filetype:doc OR filetype:docx OR filetype:xls OR filetype:xlsx OR filetype:ppt OR filetype:pptx)")),
        ("Code et fuites publiques", "Mentions sur GitHub (Google)", google(f'site:github.com "{d}"')),
        ("Code et fuites publiques", "Code GitHub (recherche GitHub, connexion GitHub requise)",
         f"https://github.com/search?q={quote_plus(chr(34) + d + chr(34))}&type=code"),
        ("Code et fuites publiques", "Pastebin", google(f'site:pastebin.com "{d}"')),
        ("Code et fuites publiques", "Autres sites de paste",
         google(f'(site:paste.ee OR site:ghostbin.com OR site:justpaste.it OR site:rentry.co) "{d}"')),
        ("Code et fuites publiques", "Trello / Notion publics", google(f'(site:trello.com OR site:notion.site) "{d}"')),
        ("Mentions", "Mentions hors du site", google(f'"{d}" -site:{d}')),
    ]
    return out


@module(name="domain_dorks", inputs={InputType.DOMAIN}, timeout=5,
        description="Domaine : liens de dorks (Google, Bing, DuckDuckGo, GitHub) à ouvrir soi-même")
async def run(query: Query, client: httpx.AsyncClient) -> list[Result]:
    # exists=None : pistes à ouvrir, pas des résultats vérifiés
    return [
        Result(module="domain_dorks", platform=label, exists=None, url=url, category="link",
               data={"kind": "search_link", "category": cat})
        for cat, label, url in links(query.value)
    ]

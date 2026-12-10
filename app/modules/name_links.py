"""Nom + prénom : liens de recherche à ouvrir soi-même (aucune requête envoyée par l'outil).

Les recherches internes de LinkedIn, Facebook et Instagram exigent un compte : on passe
par des recherches Google ciblées sur ces sites à la place.
"""
from __future__ import annotations

from urllib.parse import quote, quote_plus

import httpx

from app.core.models import InputType, Query, Result
from app.core.registry import module


PROFILE_DORKS = (
    ("Profils LinkedIn", "site:linkedin.com/in {phrase}"),
    ("Facebook", "site:facebook.com {phrase}"),
    ("Instagram", "site:instagram.com {phrase}"),
    ("X / Twitter", "(site:x.com OR site:twitter.com) {phrase}"),
)


def links(full_name: str, keyword: str | None = None) -> list[tuple[str, str, str]]:
    """(catégorie, libellé, url). Le mot-clé (ville, année…) affine les moteurs et les dorks."""
    phrase = f'"{full_name}"' + (f" {keyword}" if keyword else "")
    q = quote_plus(phrase)
    plain = quote_plus(full_name)

    def google(expr: str) -> str:
        return f"https://www.google.com/search?q={quote_plus(expr)}"

    return [
        ("Moteurs", "Google", f"https://www.google.com/search?q={q}"),
        ("Moteurs", "Bing", f"https://www.bing.com/search?q={q}"),
        ("Moteurs", "DuckDuckGo", f"https://duckduckgo.com/?q={q}"),
        ("Moteurs", "Yandex", f"https://yandex.com/search/?text={q}"),
        ("Moteurs", "Google Images", f"https://www.google.com/search?tbm=isch&q={q}"),
        *(("Dorks", label, google(template.format(phrase=phrase))) for label, template in PROFILE_DORKS),
        ("Dorks", "Documents PDF / Word", google(f"{phrase} (filetype:pdf OR filetype:doc OR filetype:docx)")),
        ("Dorks", "CV", google(f"{phrase} (CV OR resume OR curriculum)")),
        ("Réseaux", "X : comptes", f"https://x.com/search?q={plain}&f=user"),
        ("Réseaux", "TikTok : comptes", f"https://www.tiktok.com/search/user?q={plain}"),
        ("Réseaux", "GitHub : comptes", f"https://github.com/search?q={plain}&type=users"),
        ("Réseaux", "YouTube", f"https://www.youtube.com/results?search_query={plain}"),
        ("Annuaires", "Pages Blanches", f"https://www.pagesjaunes.fr/pagesblanches/recherche?quoiqui={plain}"),
        ("Annuaires", "Annuaire des entreprises (dirigeants)", f"https://annuaire-entreprises.data.gouv.fr/rechercher?terme={quote(full_name)}"),
        ("Annuaires", "WebMii", f"https://webmii.com/people?n={plain}"),
    ]


@module(name="name_links", inputs={InputType.NAME}, timeout=5,
        description="Nom + prénom : liens de recherche (moteurs, dorks, réseaux, annuaires)")
async def run(query: Query, client: httpx.AsyncClient) -> list[Result]:
    # exists=None : ce sont des pistes à ouvrir, pas des comptes vérifiés
    return [
        Result(module="name_links", platform=label, exists=None, url=url,
               data={"kind": "search_link", "category": cat})
        for cat, label, url in links(query.value, query.keyword)
    ]

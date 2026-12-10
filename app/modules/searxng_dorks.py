"""Mentions publiques de la cible dans l'index SearXNG."""
from __future__ import annotations

import os
import re
import unicodedata
from html import unescape

import httpx
import phonenumbers

from app.core.models import InputType, Query, Result
from app.core.registry import module
from app.modules.domain_dorks import DOMAIN_DORKS
from app.modules.name_links import PROFILE_DORKS
from app.modules.phone_links import variants as phone_variants

MODULE = "searxng_dorks"
MAX_REQUESTS = 3
MAX_RESULTS = 15
NOT_CONFIGURED = "Non configuré : renseignez PANDITE_SEARXNG_URL pour activer SearXNG."
EXACT = ("Mentions de la cible", "{phrase}")
GITHUB = ("Profils GitHub", "site:github.com {phrase}")
SOCIAL_SITES = " OR ".join(template.removesuffix(" {phrase}").strip("()")
                           for _, template in PROFILE_DORKS)
TEMPLATES = {
    InputType.USERNAME: (EXACT, GITHUB, *PROFILE_DORKS),
    InputType.NAME: (EXACT, *PROFILE_DORKS, GITHUB),
    InputType.EMAIL: (EXACT, GITHUB, *PROFILE_DORKS),
    InputType.PHONE: (
        ("Mention exacte (toutes les écritures)", "{phrase}"),
        ("Annuaires et pages pro",
         "(site:pagesjaunes.fr OR site:118712.fr OR site:annuaire-entreprises.data.gouv.fr "
         "OR site:societe.com) {phrase}"),
        ("Petites annonces", "site:leboncoin.fr {phrase}"),
        ("Réseaux sociaux", f"({SOCIAL_SITES}) {{phrase}}"),
    ),
    InputType.DOMAIN: tuple((label, template) for _, label, template in DOMAIN_DORKS),
}

# Les textes libres sont des termes de recherche, sans opérateurs ni raccourcis SearXNG.
TERM = re.compile(r"[\w@.+’' -]+")
SENSITIVE = re.compile(
    r"(?<![a-z0-9])(?:passwords?|mots? de passe|credentials?|identifiants voles|"
    r"leaks?|fuites?|dump|doxx?(?:ing)?|webcams?|cameras?|"
    r"configuration exposee|api[ _-]?keys?|cles? api)(?![a-z0-9])"
)
RESTRICTED_SITE = re.compile(
    r"(?:^|\.)(?:pastebin\.com|paste\.ee|ghostbin\.com|justpaste\.it|rentry\.co)$"
)


def configured_url() -> str:
    return os.environ.get("PANDITE_SEARXNG_URL", "").strip()


def normalize(value: str) -> str:
    folded = unicodedata.normalize("NFKD", value.casefold())
    return " ".join("".join(c for c in folded if not unicodedata.combining(c)).split())


def public_term(value: str) -> str:
    if not TERM.fullmatch(value) or not any(c.isalnum() for c in value) or SENSITIVE.search(normalize(value)):
        raise ValueError("Saisissez des termes de présence publique sans opérateur de recherche.")
    return value


def public_site(domain: str) -> str:
    if RESTRICTED_SITE.search(domain):
        raise ValueError("Ce site sort du périmètre de la recherche de présence publique.")
    return domain


def expression(query: Query, template: str, exact: bool = True) -> str:
    value = public_term(query.value)
    domain = public_site(value) if query.type is InputType.DOMAIN else ""
    if query.type is InputType.PHONE:
        number = phonenumbers.parse(value)
        international = phonenumbers.format_number(number, phonenumbers.PhoneNumberFormat.INTERNATIONAL)
        variants = dict.fromkeys([*phone_variants(number), "00" + international[1:]])
        phrase = "(" + " OR ".join(f'"{variant}"' for variant in variants) + ")"
    else:
        phrase = f'"{value}"' if exact else value
    return template.format(phrase=phrase, domain=domain)


def _target_matcher(query: Query):
    if query.type is not InputType.PHONE:
        target = re.compile(rf"(?<!\w){re.escape(normalize(query.value))}(?!\w)")
        return lambda text: bool(target.search(normalize(text)))

    number = phonenumbers.parse(query.value)
    region = phonenumbers.region_code_for_number(number)
    # La région de la cible permet le format local. FR permet aussi le préfixe 00.
    regions = dict.fromkeys((region, "FR"))

    def matches(text: str) -> bool:
        return any(
            phonenumbers.format_number(match.number, phonenumbers.PhoneNumberFormat.E164) == query.value
            for country in regions
            for match in phonenumbers.PhoneNumberMatcher(text, country)
        )

    return matches


def _status(message: str, *, status: str | None = None) -> Result:
    return Result(module=MODULE, platform="SearXNG", exists=None,
                  category="info", error=message, status_detail=status)


def _plain_text(value: object) -> str:
    if not isinstance(value, str):
        return ""
    return " ".join(unescape(re.sub(r"<[^>]*>", "", value)).split())


def _http_url(value: object) -> httpx.URL | None:
    if isinstance(value, str):
        try:
            url = httpx.URL(value)
            if url.scheme in {"http", "https"} and url.host and not url.userinfo:
                return url
        except (httpx.InvalidURL, ValueError):
            pass
    return None


async def search(client: httpx.AsyncClient, query: Query, expressions: list[str]) -> list[Result]:
    base = configured_url()
    if not base:
        return [_status(NOT_CONFIGURED, status="not_configured")]
    url = _http_url(base)
    if url is None or url.query or url.fragment:
        return [_status("PANDITE_SEARXNG_URL invalide. Indiquez l’URL de base HTTP(S) de SearXNG.")]

    matches_target = _target_matcher(query)
    results: dict[str, Result] = {}
    last_error = None
    answered = False
    endpoint = url.copy_with(path=url.path.rstrip("/") + "/search")
    for dork in expressions[:MAX_REQUESTS]:
        try:
            response = await client.post(endpoint, data={"q": dork, "format": "json"},
                                         follow_redirects=False, timeout=7)
            response.raise_for_status()
            payload = response.json()
            if not isinstance(payload, dict) or not isinstance(payload.get("results"), list):
                raise ValueError("champ results manquant")
        except httpx.HTTPStatusError as exc:
            last_error = f"SearXNG a renvoyé HTTP {exc.response.status_code}. Vérifiez que le format JSON est activé."
            continue
        except httpx.RequestError:
            last_error = "SearXNG injoignable ou délai dépassé."
            continue
        except ValueError:
            last_error = "Réponse JSON de SearXNG invalide."
            continue

        answered = True
        for row in payload["results"]:
            if not isinstance(row, dict):
                continue
            title, snippet = _plain_text(row.get("title")), _plain_text(row.get("content"))
            if not (matches_target(title) or matches_target(snippet)):
                continue
            link = _http_url(row.get("url"))
            if link is None:
                continue
            key = str(link.copy_with(fragment=None))
            if key not in results:
                results[key] = Result(
                    module=MODULE, platform=title or link.host, exists=True, url=key, domain=link.host,
                    category="info", confirmation="possible",
                    confirmation_reason="Mention de la cible dans le titre ou l’extrait indexé.",
                    data={"extrait": snippet} if snippet else {},
                )
            if len(results) >= MAX_RESULTS:
                return list(results.values())
    if not answered and last_error:
        return [_status(last_error)]
    return list(results.values())


# actif par défaut seulement si SearXNG est configuré : sinon il échouerait à chaque recherche
@module(name=MODULE, inputs=set(TEMPLATES), timeout=24, enabled=bool(configured_url()),
        description="SearXNG : mentions publiques dans les titres ou extraits indexés")
async def run(query: Query, client: httpx.AsyncClient) -> list[Result]:
    if not configured_url():
        return [_status(NOT_CONFIGURED, status="not_configured")]
    try:
        limit = 1 if query.type is InputType.PHONE else MAX_REQUESTS
        expressions = [expression(query, template) for _, template in TEMPLATES[query.type][:limit]]
    except ValueError as exc:
        return [_status(str(exc))]
    return await search(client, query, expressions)

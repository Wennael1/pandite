"""Mentions publiques de la cible dans l'index SearXNG."""
from __future__ import annotations

import asyncio
import base64
import math
import os
import re
import unicodedata
from collections.abc import Callable
from html import unescape
from urllib.parse import unquote

import httpx
import phonenumbers

from app.core.models import InputType, Query, Result
from app.core.names import split_name
from app.core.registry import module
from app.modules.domain_dorks import DOMAIN_DORKS
from app.modules.name_links import PROFILE_DORKS
from app.modules.phone_links import variants as phone_variants

MODULE = "searxng_dorks"
MODULE_TIMEOUT = 90
MAX_RESULTS = 30
NOT_CONFIGURED = "Non configuré : renseignez PANDITE_SEARXNG_URL pour activer SearXNG."
EXACT = ("Mentions de la cible", "{phrase}")
GITHUB = ("Profils GitHub", "site:github.com {phrase}")
PROFILE_SITES = ("github.com", "linkedin.com", "facebook.com")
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
    return " ".join(_without_accents(value).casefold().split())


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


def _without_accents(value: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", value) if not unicodedata.combining(c))


def automatic_expressions(query: Query) -> list[str]:
    value = public_term(query.value)
    phrase = f'"{value}"'
    if query.type is InputType.NAME:
        splits = split_name(value)[:2]
        names = [value, *(f"{last} {first}" for first, last in splits)]
        names += [name.replace("’", "'") for name in names if "’" in name]
        names += [_without_accents(name) for name in names]
        searches = [f'"{public_term(name)}"' for name in dict.fromkeys(names)]
        plain_name = _without_accents(value).replace("’", "'")
        phrase = f'"{plain_name}"'
        themes = []
        if query.keyword:
            keyword = public_term(query.keyword)
            if re.search(r"\b(?:AND|OR|NOT)\b|(?:^|\s)[+-]", keyword):
                keyword = f'"{keyword}"'
            themes.append(keyword)
        themes.extend((
            "club", "résultats course", "apprenti", "alternance", "filetype:pdf",
            "site:linkedin.com", "site:facebook.com", "site:instagram.com",
        ))
        return list(dict.fromkeys([*searches, *(f"{phrase} {theme}" for theme in themes)]))
    if query.type is InputType.EMAIL:
        local = public_term(value.rsplit("@", 1)[0])
        return [phrase, f'"{local}"', *(f"{phrase} site:{site}" for site in PROFILE_SITES)]
    if query.type is InputType.USERNAME:
        return [phrase, *(f"{phrase} site:{site}" for site in PROFILE_SITES)]
    if query.type is InputType.PHONE:
        number = phonenumbers.parse(value)
        fmt = phonenumbers.PhoneNumberFormat
        international = phonenumbers.format_number(number, fmt.INTERNATIONAL)
        national = phonenumbers.format_number(number, fmt.NATIONAL).replace("(", "").replace(")", "")
        digits = "".join(c for c in national if c.isdigit())
        return [f'"{variant}"' for variant in dict.fromkeys((international, national, digits, value))]
    return [phrase, *(expression(query, template) for _, template in TEMPLATES[query.type][:3])]


def _status(message: str, *, status: str | None = None, engines: dict | None = None) -> Result:
    return Result(module=MODULE, platform="SearXNG", exists=None,
                  category="info", error=message, status_detail=status,
                  data={"moteurs_en_échec": engines} if engines else {})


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


def _redirect(link: httpx.URL, base: httpx.URL) -> bool:
    host = link.host.removeprefix("www.")
    path = link.path
    return (link.host == base.host or path.startswith("/go/v1/")
            or ((host == "bing.com" or host.endswith(".bing.com")) and path.startswith("/ck/a"))
            or (host == "duckduckgo.com" and path.rstrip("/") == "/l")
            or (host.endswith("search.yahoo.com") and "/RU=" in path)
            or (host.startswith("google.") and path in {"/url", "/imgres"})
            or (host == "startpage.com" and path.startswith("/do/redirect")))


def _result_url(row: dict, base: httpx.URL) -> httpx.URL | None:
    link = _http_url(row.get("url"))
    if link and not _redirect(link, base):
        return None if RESTRICTED_SITE.search(link.host.rstrip(".")) else link
    candidates = [row.get(key) for key in ("original_url", "target_url", "real_url", "resolved_url",
                                            "redirect_url", "href")]
    if link:
        candidates.extend(link.params.get(key) for key in ("url", "target", "uddg", "q"))
        if link.host.endswith("search.yahoo.com") and "/RU=" in link.path:
            candidates.append(link.path.split("/RU=", 1)[1].split("/RK=", 1)[0].split("/RS=", 1)[0])
        if link.host.endswith(".bing.com") or link.host == "bing.com":
            encoded = link.params.get("u", "")
            if encoded.startswith("a1"):
                encoded = encoded[2:]
                try:
                    candidates.append(base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4)).decode())
                except ValueError:
                    pass
    for candidate in candidates:
        resolved = _http_url(candidate)
        if resolved and not _redirect(resolved, base) and not RESTRICTED_SITE.search(resolved.host.rstrip(".")):
            return resolved
    return None


def _target_matcher(query: Query) -> Callable[..., bool]:
    if query.type is InputType.PHONE:
        matches_number = _phone_matcher(query)
        return lambda *fields: any(matches_number(field) for field in fields)

    if query.type is InputType.NAME:
        patterns = [re.compile(rf"(?<![^\W_]){re.escape(part)}(?![^\W_])")
                    for part in re.findall(r"[^\W_]+", normalize(query.value))]

        def matches_name(*fields: str) -> bool:
            text = normalize(" ".join(fields))
            return all(pattern.search(text) for pattern in patterns)

        return matches_name

    value = re.escape(query.value.casefold())
    atom = r"-\w@+%" if query.type is InputType.EMAIL else r"-\w"
    pattern = re.compile(rf"(?<![{atom}.]){value}(?![{atom}]|\.\w)")
    return lambda *fields: any(pattern.search(field.casefold()) for field in fields)


def _phone_matcher(query: Query) -> Callable[[str], bool]:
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


def _delay() -> float:
    try:
        delay = float(os.environ.get("PANDITE_SEARXNG_DELAY", "2"))
    except ValueError:
        return 2
    return delay if math.isfinite(delay) and delay >= 0 else 2


async def _configured_engines(client: httpx.AsyncClient, url: httpx.URL) -> dict[str, bool]:
    try:
        response = await client.get(url.copy_with(path=url.path.rstrip("/") + "/config"),
                                    follow_redirects=False, timeout=3)
        response.raise_for_status()
        return {engine["name"]: engine.get("paging", True) for engine in response.json()["engines"]
                if engine["enabled"] and "general" in engine["categories"]}
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        return {}


def _engine_failures(payload: dict) -> dict[str, str]:
    failures = {}
    rows = payload.get("unresponsive_engines")
    if isinstance(rows, list):
        for pair in rows:
            if isinstance(pair, (list, tuple)) and len(pair) == 2 and all(isinstance(v, str) for v in pair):
                name, message = pair
                failures[name] = message
    return failures


def _blocking_status(message: str) -> str | None:
    message = message.casefold()
    if any(marker in message for marker in ("captcha", "blocked", "forbidden", "403")):
        return "blocked"
    if any(marker in message for marker in ("too many requests", "rate limit", "429")):
        return "quota"
    return None


def _failure_status(failures: dict[str, str], blocking: dict[str, str]) -> Result:
    status = "blocked" if "blocked" in blocking.values() else "quota"
    return _status(f"Moteurs SearXNG en échec ({', '.join(sorted(failures))}).", status=status, engines=failures)


def _add_mentions(rows: list, results: dict[str, Result], matches_target: Callable[..., bool],
                  url: httpx.URL, dork: str) -> None:
    for row in rows:
        if not isinstance(row, dict) or (link := _result_url(row, url)) is None:
            continue
        key = str(link.copy_with(fragment=None))
        published = row.get("publishedDate")
        published = published.strip() if isinstance(published, str) else ""
        if key in results:
            if published:
                results[key].data.setdefault("date_publication", published)
            continue
        title, snippet = _plain_text(row.get("title")), _plain_text(row.get("content"))
        if not matches_target(title, snippet, unquote(key)):
            continue
        data = {"requête": dork}
        if snippet:
            data["extrait"] = snippet
        if published:
            data["date_publication"] = published
        results[key] = Result(
            module=MODULE, platform=title or link.host, exists=True, url=key, domain=link.host,
            category="info", confirmation="possible",
            confirmation_reason="Mention de la cible dans le titre, l’extrait indexé ou l’URL.",
            data=data,
        )
        if len(results) >= MAX_RESULTS:
            break


async def search(client: httpx.AsyncClient, query: Query, expressions: list[str], *,
                 pages: int = 1, budget: float | None = None) -> list[Result]:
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
    engines = None
    already_requested = False
    delay = _delay()
    locale = {"locale": "fr-FR", "language": "fr-FR"} if query.type is InputType.NAME else {"locale": "en"}
    endpoint = url.copy_with(path=url.path.rstrip("/") + "/search")
    try:
        async with asyncio.timeout(budget):
            for index, dork in enumerate(expressions):
                for page in range(1, (pages if index == 0 else 1) + 1):
                    if already_requested and delay:
                        await asyncio.sleep(delay)
                    already_requested = True
                    try:
                        response = await client.post(
                            endpoint, data={"q": dork, "format": "json", "pageno": page,
                                            "categories": "general", **locale},
                            follow_redirects=False, timeout=7,
                        )
                        if response.status_code == 429:
                            return [*results.values(), _status("SearXNG a renvoyé HTTP 429.", status="quota")]
                        response.raise_for_status()
                        payload = response.json()
                        if not isinstance(payload, dict) or not isinstance(payload.get("results"), list):
                            raise ValueError("champ results manquant")
                    except httpx.HTTPStatusError as exc:
                        last_error = _status(f"SearXNG a renvoyé HTTP {exc.response.status_code}. "
                                             "Vérifiez que le format JSON est activé.")
                        continue
                    except httpx.RequestError:
                        last_error = _status("SearXNG injoignable ou délai dépassé.")
                        continue
                    except ValueError:
                        last_error = _status("Réponse JSON de SearXNG invalide.")
                        continue

                    rows = payload["results"]
                    failures = _engine_failures(payload)
                    blocking = {name: status for name, message in failures.items()
                                if (status := _blocking_status(message))}
                    if not rows and blocking:
                        if engines is None:
                            engines = await _configured_engines(client, url)
                        active = {name for name, paging in engines.items() if page == 1 or paging}
                        if not active or active <= failures.keys():
                            last_error = _failure_status(failures, blocking)
                            if engines and engines.keys() <= failures.keys():
                                return [*results.values(), last_error]
                            continue
                    answered = True
                    if len(results) < MAX_RESULTS:
                        _add_mentions(rows, results, matches_target, url, dork)
    except TimeoutError:
        return [*results.values(), _status("Budget de temps SearXNG dépassé.", status="timeout")]
    if not answered and last_error:
        return [last_error]
    return list(results.values())


# actif par défaut seulement si SearXNG est configuré : sinon il échouerait à chaque recherche
@module(name=MODULE, inputs=set(TEMPLATES), timeout=MODULE_TIMEOUT, enabled=bool(configured_url()),
        description="SearXNG : mentions publiques dans les titres, extraits ou URL indexés")
async def run(query: Query, client: httpx.AsyncClient) -> list[Result]:
    if not configured_url():
        return [_status(NOT_CONFIGURED, status="not_configured")]
    try:
        expressions = automatic_expressions(query)
    except ValueError as exc:
        return [_status(str(exc))]
    # Laisser au module le temps de rendre les mentions avant l'annulation par le cœur.
    return await search(client, query, expressions, pages=2, budget=MODULE_TIMEOUT - 1)

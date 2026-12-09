"""Pseudo : sites WhatsMyName (données embarquées dans app/resources/wmn-data.json).

Deux modules :
- `wmn` (actif par défaut) : 43 grandes plateformes ;
- `wmn_all` (désactivé, à demander explicitement) : les ~690 sites.

Présent si code HTTP == e_code ET e_string dans la page ; absent si m_string est dans la page,
ou si code == m_code quand m_code != e_code ; sinon inconnu (voir evaluate).
Confiance d'un « présent » : haute, ou moyenne si le site est derrière une protection
anti-bot (Cloudflare, etc.), dont les réponses sont moins stables.
"""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone
from time import monotonic
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from app.core.icons import UA
from app.core.models import InputType, Query, Result
from app.core.registry import module
from app.core.tasks import run_bounded

DATA = Path(__file__).resolve().parent.parent / "resources" / "wmn-data.json"
# hors périmètre : bases de fuites (HudsonRock = logs d'infostealers) ;
# faux positifs : StackOverflow cherche par nom affiché PARTIEL (inname=), pas par identifiant unique
EXCLUDED = {"HudsonRock", "StackOverflow"}
SITES: list[dict] = [s for s in json.loads(DATA.read_text(encoding="utf-8"))["sites"]
                     if s.get("valid", True) and s["name"] not in EXCLUDED]

TOP = {
    "about.me", "Behance", "Bitbucket", "Bluesky Username", "Chess.com", "CodePen", "DeviantArt",
    "Docker Hub (User)", "Dribbble", "Facebook", "Flickr", "GitHub (User)", "GitLab", "Gravatar",
    "Imgur", "Kaggle", "Keybase", "Ko-Fi", "Last.fm", "lichess.org", "Linktree",
    "Medium", "npm", "Patreon", "Pinterest", "Producthunt", "pypi", "Reddit", "Replit", "Roblox",
    "Snapchat", "SoundCloud", "Spotify", "Steam", "Telegram", "Threads", "TikTok", "Trello",
    "tumblr", "Twitch", "Vimeo", "X", "YouTube User2",
}
TOP_SITES = [s for s in SITES if s["name"] in TOP]
# sites dont la vérification teste seulement la disponibilité du pseudo (formulaire d'inscription), pas un profil
AVAILABILITY_SITES = {"X", "Roblox"}

# sans ces cookies, YouTube/Google renvoient la page de consentement RGPD au lieu du profil
CONSENT_HOSTS = ("youtube.com", "google.com")
CONSENT_COOKIE = "CONSENT=YES+1; SOCS=CAI"
REQUEST_TIMEOUT = 10
CONCURRENCY = 40


def _host(url: str) -> str:
    host = urlsplit(url).hostname or ""
    return host.removeprefix("www.")


def evaluate(site: dict, status: int, text: str) -> tuple[bool | None, str | None]:
    """(existe, confiance)."""
    found = status == site["e_code"] and site["e_string"] in text
    # signal d'absence : le texte d'absence, ou le code d'absence s'il diffère du code de présence
    # (si les deux valent 200, le code seul ne prouve rien : c'était un faux négatif sur Reddit)
    missing = bool(site["m_string"]) and site["m_string"] in text or (
        status == site["m_code"] and site["m_code"] != site["e_code"])
    if found and not missing:
        return True, "moyenne" if site.get("protection") else "haute"
    if missing and not found:
        return False, None
    return None, None


async def check(site: dict, username: str, client: httpx.AsyncClient, module_name: str) -> Result:
    account = username
    for ch in site.get("strip_bad_char", ""):
        account = account.replace(ch, "")
    check_url = site["uri_check"].replace("{account}", account)
    profile_url = site.get("uri_pretty", site["uri_check"]).replace("{account}", account)
    base = dict(module=module_name, platform=site["name"], url=profile_url, evidence_url=check_url, domain=_host(profile_url),
                data={"category": site.get("cat")})

    headers = {"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9", **site.get("headers", {})}
    if _host(check_url).endswith(CONSENT_HOSTS):
        headers["Cookie"] = CONSENT_COOKIE
    for attempt in range(2):
        try:
            if "post_body" in site:
                r = await client.post(check_url, content=site["post_body"].replace("{account}", account),
                                      headers=headers, timeout=REQUEST_TIMEOUT, follow_redirects=False)
            else:
                # WhatsMyName compare le code de la première réponse (souvent 301/302 = absent) : pas de redirection
                r = await client.get(check_url, headers=headers, timeout=REQUEST_TIMEOUT, follow_redirects=False)
            break
        except (httpx.ConnectTimeout, httpx.ConnectError, httpx.ReadTimeout) as e:
            # coupure réseau passagère (connexions lentes constatées) : une seule nouvelle tentative
            if attempt == 1:
                return Result(**base, exists=None, error=type(e).__name__)
        except httpx.HTTPError as e:
            return Result(**base, exists=None, error=type(e).__name__)

    exists, confidence = evaluate(site, r.status_code, r.text)
    if confidence:
        base["data"]["confidence"] = confidence
    if site["name"] in AVAILABILITY_SITES:
        base["availability"] = "taken" if exists else "available" if exists is False else "unknown"
    if exists and site["name"] in AVAILABILITY_SITES:
        # le site dit seulement « pseudo déjà pris » : aucun profil vu, ne peut pas servir seul de preuve
        base["data"]["confidence"] = "pseudo pris (profil non vérifié)"
        base["data"]["_availability_only"] = True
    return Result(**base, exists=exists, error=None if exists is not None else f"réponse ambiguë (HTTP {r.status_code})")


async def scan(sites: list[dict], query: Query, client: httpx.AsyncClient, module_name: str, deadline: float) -> list[Result]:
    sem = asyncio.Semaphore(CONCURRENCY)

    async def one(site):
        async with sem:
            start = monotonic()
            result = await check(site, query.value, client, module_name)
            result.latency = monotonic() - start
            result.collected_at = datetime.now(timezone.utc)
            return result

    by_name = {s["name"]: s for s in sites}
    results = []
    for o in await run_bounded({s["name"]: one(s) for s in sites}, deadline):
        if o.value is not None:
            results.append(o.value)
        else:  # non terminé avant la limite ou exception : inconnu plutôt que perdre tout le module
            site = by_name[o.key]
            results.append(Result(module=module_name, platform=site["name"], exists=None,
                                  error="temps dépassé" if o.timed_out else f"{type(o.error).__name__}: {o.error}"[:200]))
    return results


@module(name="wmn", inputs={InputType.USERNAME}, timeout=60,
        description=f"WhatsMyName, {len(TOP_SITES)} grandes plateformes (mode simple)")
async def run(query: Query, client: httpx.AsyncClient) -> list[Result]:
    return await scan(TOP_SITES, query, client, "wmn", deadline=50)


@module(name="wmn_all", inputs={InputType.USERNAME}, timeout=240, enabled=False,
        description=f"WhatsMyName, {len(SITES)} sites (mode avancé, plus lent)")
async def run_all(query: Query, client: httpx.AsyncClient) -> list[Result]:
    return await scan(SITES, query, client, "wmn_all", deadline=220)

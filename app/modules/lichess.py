"""Profil public Lichess (API officielle, sans jeton).

GET https://lichess.org/api/user/<pseudo> (testé le 2026-12-09) : {"id", "username", "createdAt", "seenAt"
(ms Unix), "profile": {"realName", "bio", "flag", "links" (une adresse par ligne, sans schéma)},
"streamer": {"twitch": {"channel"}, "youTube": {"channel"}}, "disabled"?, "tosViolation"?, "count", ...} ;
inconnu -> 404 {"error": "Not found"}. Insensible à la casse.

WhatsMyName couvre l'existence (autocomplétion) ; ce module ajoute les dates, le nom réel déclaré,
le pays et les liens du profil (pivots dont la force dépend de la confirmation du profil).
"""
import re
from datetime import datetime, timezone
from urllib.parse import urlsplit

import httpx

from app.core.http import PANDITE_UA, get_with_retry
from app.core.models import InputType, Pivot, Query, Result
from app.core.registry import module

API = "https://lichess.org/api/user"
USERNAME = re.compile(r"[A-Za-z0-9_-]{2,30}")
HEADERS = {"Accept": "application/json", "User-Agent": PANDITE_UA}
# liens du profil reconnus comme compte : domaine -> nom ; le pseudo est le 1er segment du chemin
LINK_HOSTS = {"github.com": "GitHub", "gitlab.com": "GitLab", "twitch.tv": "Twitch", "x.com": "X",
              "twitter.com": "X", "instagram.com": "Instagram", "youtube.com": "YouTube", "codeberg.org": "Codeberg"}
SEGMENT = re.compile(r"@?([A-Za-z0-9_.-]{2,40})")


def _iso(ms) -> str | None:
    return datetime.fromtimestamp(ms / 1000, timezone.utc).isoformat(timespec="seconds") if type(ms) is int and ms > 0 else None


def link_pivots(urls: list[str], username: str) -> list[Pivot]:
    out: dict[str, Pivot] = {}
    for raw in urls:
        url = raw if "://" in raw else f"https://{raw}"
        parts = urlsplit(url.strip())
        host = (parts.hostname or "").removeprefix("www.")
        name = LINK_HOSTS.get(host)
        segments = [s for s in parts.path.split("/") if s]
        if not name or not segments:
            continue
        # youtube.com/user/… ou /channel/… : identifiant hérité, pas le pseudo @ actuel
        if host == "youtube.com" and not segments[0].startswith("@"):
            continue
        match = SEGMENT.fullmatch(segments[0])
        if match:
            out.setdefault(f"{host}/{match.group(1).lower()}", Pivot(
                type=InputType.USERNAME, value=match.group(1), strong=False, profile_link=True,
                domain="x.com" if host == "twitter.com" else host,
                source=f"Lichess : lien {name} du profil {username}"))
    return list(out.values())


@module(name="lichess", inputs={InputType.USERNAME}, timeout=18, description="Profil public Lichess")
async def run(query: Query, client: httpx.AsyncClient) -> list[Result]:
    username = query.value.lstrip("@")
    base = dict(module="lichess", platform="Lichess", domain="lichess.org")
    if not USERNAME.fullmatch(username):
        return [Result(**base, exists=False)]
    try:
        response = await get_with_retry(client, f"{API}/{username}", headers=HEADERS, follow_redirects=False)
        user = response.json() if response.status_code in (200, 404) else None
    except httpx.HTTPError as exc:
        return [Result(**base, exists=None, error=f"API Lichess : {type(exc).__name__}")]
    except ValueError:
        user = None
    if isinstance(user, dict):
        if response.status_code == 404 and user.get("error") == "Not found":
            return [Result(**base, exists=False)]
        login = user.get("username")
        if response.status_code == 200 and isinstance(login, str) and login.lower() == username.lower():
            profile = user.get("profile") if isinstance(user.get("profile"), dict) else {}
            streamer = user.get("streamer") if isinstance(user.get("streamer"), dict) else {}
            links = [line.strip() for line in str(profile.get("links") or "").splitlines() if line.strip()]
            links += [s["channel"] for s in streamer.values()
                      if isinstance(s, dict) and isinstance(s.get("channel"), str)]
            data = {"username": login, "full_name": profile.get("realName"), "bio": profile.get("bio"),
                    "country": profile.get("flag"), "created": _iso(user.get("createdAt")),
                    "last_seen": _iso(user.get("seenAt")), "links": links or None,
                    "closed": True if user.get("disabled") else None,
                    "tos_violation": True if user.get("tosViolation") else None}
            return [Result(**base, exists=True, url=f"https://lichess.org/@/{login}", evidence_url=f"{API}/{login}",
                           data={k: v for k, v in data.items() if v not in (None, "")},
                           pivots=link_pivots(links, login))]
    return [Result(**base, exists=None, error=f"Réponse Lichess inattendue (HTTP {response.status_code})")]

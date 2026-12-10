"""Profil public Chess.com (API publique PubAPI, sans clé).

GET https://api.chess.com/pub/player/<pseudo en minuscules> (testé le 2026-12-09) : {"player_id", "username",
"name", "url", "avatar", "country" (URL …/country/XX), "location", "joined", "last_online" (horodatages Unix),
"title", "status", "twitch_url", "streaming_platforms": [{"type", "channel_url"}]} ;
inconnu -> 404 {"code": 0, "message": "User \"…\" not found."}. Un pseudo en majuscules est refusé
(« Invalid values ») et une requête sans User-Agent reçoit la page anti-robot de Cloudflare.

WhatsMyName couvre l'existence ; ce module ajoute les dates d'inscription / dernière connexion, le pays
et les chaînes de streaming déclarées (pivots dont la force dépend de la confirmation du profil).
"""
import re
from datetime import datetime, timezone
from urllib.parse import urlsplit

import httpx

from app.core.http import PANDITE_UA, get_with_retry
from app.core.models import InputType, Pivot, Query, Result
from app.core.registry import module

API = "https://api.chess.com/pub/player"
USERNAME = re.compile(r"[a-z0-9_-]{3,25}")
HEADERS = {"Accept": "application/json", "User-Agent": PANDITE_UA}
# chaîne déclarée -> (domaine, nom de la plateforme)
CHANNEL_HOSTS = {"twitch.tv": "Twitch", "www.twitch.tv": "Twitch", "kick.com": "Kick",
                 "youtube.com": "YouTube", "www.youtube.com": "YouTube"}
CHANNEL_NAME = re.compile(r"/@?([A-Za-z0-9_.-]{2,40})/?")


def _iso(value) -> str | None:
    return datetime.fromtimestamp(value, timezone.utc).isoformat() if type(value) is int and value > 0 else None


def channel_pivots(profile: dict, username: str) -> list[Pivot]:
    urls = [p.get("channel_url") for p in profile.get("streaming_platforms") or [] if isinstance(p, dict)]
    urls.append(profile.get("twitch_url"))
    out: dict[str, Pivot] = {}
    for url in urls:
        if not isinstance(url, str):
            continue
        parts = urlsplit(url)
        name = CHANNEL_HOSTS.get(parts.hostname or "")
        match = CHANNEL_NAME.fullmatch(parts.path)
        # youtube.com/channel/UC… n'est pas un pseudo
        if not name or not match or (name == "YouTube" and not parts.path.startswith("/@")):
            continue
        handle = match.group(1)
        domain = (parts.hostname or "").removeprefix("www.")
        out.setdefault(f"{domain}/{handle.lower()}", Pivot(
            type=InputType.USERNAME, value=handle, strong=False, profile_link=True, domain=domain,
            source=f"Chess.com : chaîne {name} déclarée par {username}"))
    return list(out.values())


@module(name="chesscom", inputs={InputType.USERNAME}, timeout=18, description="Profil public Chess.com")
async def run(query: Query, client: httpx.AsyncClient) -> list[Result]:
    username = query.value.lstrip("@").lower()
    base = dict(module="chesscom", platform="Chess.com", domain="chess.com")
    if not USERNAME.fullmatch(username):
        return [Result(**base, exists=False)]
    try:
        response = await get_with_retry(client, f"{API}/{username}", headers=HEADERS, follow_redirects=False)
        profile = response.json() if response.status_code in (200, 404) else None
    except httpx.HTTPError as exc:
        return [Result(**base, exists=None, error=f"API Chess.com : {type(exc).__name__}")]
    except ValueError:
        profile = None
    if isinstance(profile, dict):
        if response.status_code == 404 and "not found" in str(profile.get("message")):
            return [Result(**base, exists=False)]
        if response.status_code == 200 and profile.get("username") == username:
            country = profile.get("country")
            data = {"username": username, "full_name": profile.get("name"), "location": profile.get("location"),
                    "country": country.rsplit("/", 1)[-1] if isinstance(country, str) else None,
                    "created": _iso(profile.get("joined")), "last_online": _iso(profile.get("last_online")),
                    "title": profile.get("title"), "avatar": profile.get("avatar"),
                    "player_id": profile.get("player_id")}
            url = profile.get("url") if isinstance(profile.get("url"), str) else f"https://www.chess.com/member/{username}"
            return [Result(**base, exists=True, url=url, evidence_url=f"{API}/{username}",
                           data={k: v for k, v in data.items() if v not in (None, "")},
                           pivots=channel_pivots(profile, username))]
    return [Result(**base, exists=None, error=f"Réponse Chess.com inattendue (HTTP {response.status_code})")]

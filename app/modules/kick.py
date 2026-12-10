"""Chaîne publique Kick (API du site, sans clé).

GET https://kick.com/api/v2/channels/<pseudo> (testé le 2026-12-09) : {"id", "user_id", "slug", "is_banned",
"verified", "followers_count", "user": {"username", "bio", "instagram", "twitter", "youtube", "discord",
"tiktok", "facebook", "profile_pic"}, ...} ; inconnu -> 404 {"message": "Channel not found."}.
Insensible à la casse. Le site est derrière Cloudflare : un 403 HTML reste « inconnu ».

WhatsMyName couvre l'existence ; ce module ajoute la bio et les réseaux déclarés sur la chaîne
(pivots dont la force dépend de la confirmation du profil).
"""
import re

import httpx

from app.core.http import PANDITE_UA, get_with_retry
from app.core.models import InputType, Pivot, Query, Result
from app.core.registry import module

API = "https://kick.com/api/v2/channels"
USERNAME = re.compile(r"[A-Za-z0-9_-]{2,30}")
HEADERS = {"Accept": "application/json", "User-Agent": PANDITE_UA}
# champ de l'API -> (domaine, nom) ; youtube n'est retenu que sous la forme « @pseudo »
SOCIALS = {"twitter": ("x.com", "X"), "instagram": ("instagram.com", "Instagram"), "tiktok": ("tiktok.com", "TikTok"),
           "youtube": ("youtube.com", "YouTube")}
HANDLE = re.compile(r"@?([A-Za-z0-9_.-]{2,40})")


def social_pivots(user: dict, username: str) -> list[Pivot]:
    out = []
    for key, (domain, name) in SOCIALS.items():
        raw = user.get(key)
        if not isinstance(raw, str) or not raw.strip():
            continue
        value = raw.strip().strip("/")
        if key == "youtube" and not value.startswith("@"):
            continue  # « channel/UC… » : identifiant de chaîne, pas un pseudo
        match = HANDLE.fullmatch(value)
        if match:
            out.append(Pivot(type=InputType.USERNAME, value=match.group(1), strong=False, profile_link=True,
                             domain=domain, source=f"Kick : compte {name} déclaré par {username}"))
    return out


@module(name="kick", inputs={InputType.USERNAME}, timeout=18, description="Chaîne publique Kick")
async def run(query: Query, client: httpx.AsyncClient) -> list[Result]:
    username = query.value.lstrip("@")
    base = dict(module="kick", platform="Kick", domain="kick.com")
    if not USERNAME.fullmatch(username):
        return [Result(**base, exists=False)]
    try:
        response = await get_with_retry(client, f"{API}/{username}", headers=HEADERS, follow_redirects=False)
        channel = response.json() if response.status_code in (200, 404) else None
    except httpx.HTTPError as exc:
        return [Result(**base, exists=None, error=f"API Kick : {type(exc).__name__}")]
    except ValueError:
        channel = None
    if isinstance(channel, dict):
        if response.status_code == 404 and channel.get("message") == "Channel not found.":
            return [Result(**base, exists=False)]
        user = channel.get("user") if isinstance(channel.get("user"), dict) else {}
        slug = channel.get("slug")
        if response.status_code == 200 and isinstance(slug, str) and slug.lower() == username.lower():
            socials = {k: user.get(k).strip().strip("/") for k in (*SOCIALS, "discord", "facebook")
                       if isinstance(user.get(k), str) and user.get(k).strip()}
            data = {"username": user.get("username") or slug, "bio": user.get("bio"),
                    "avatar": user.get("profile_pic"), "followers": channel.get("followers_count"),
                    "verified": channel.get("verified") is True or None,
                    "banned": channel.get("is_banned") is True or None, "socials": socials or None}
            return [Result(**base, exists=True, url=f"https://kick.com/{slug}", evidence_url=f"{API}/{slug}",
                           data={k: v for k, v in data.items() if v not in (None, "")},
                           pivots=social_pivots(user, slug))]
    return [Result(**base, exists=None, error=f"Réponse Kick inattendue (HTTP {response.status_code})")]

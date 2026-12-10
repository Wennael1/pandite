"""Profils publics via l'API Forem de dev.to."""
import re

import httpx

from app.core.http import PANDITE_UA, get_with_retry
from app.core.models import InputType, Pivot, Query, Result
from app.core.registry import module

API = "https://dev.to/api/users/by_username"
USERNAME = re.compile(r"[a-z0-9_]+")
LINKED_HANDLE = re.compile(r"[A-Za-z0-9_-]{1,39}")
# comptes GitHub / X rattachés au profil dev.to (champs github_username / twitter_username de l'API)
LINKED = (("github_username", "GitHub", "github.com"), ("twitter_username", "X", "x.com"))


def linked_pivots(profile: dict, username: str) -> list[Pivot]:
    """Pivots dont la force dépend de la confirmation du profil dev.to lui-même."""
    out = []
    for key, name, domain in LINKED:
        handle = profile.get(key)
        if isinstance(handle, str) and LINKED_HANDLE.fullmatch(handle.lstrip("@")):
            out.append(Pivot(type=InputType.USERNAME, value=handle.lstrip("@"), strong=False, profile_link=True,
                             domain=domain, source=f"dev.to : compte {name} lié au profil {username}"))
    return out


@module(name="devto", inputs={InputType.USERNAME}, timeout=18, description="Profil public dev.to")
async def run(query: Query, client: httpx.AsyncClient) -> list[Result]:
    username = query.value.lower()
    base = dict(module="devto", platform="dev.to", domain="dev.to")
    if not USERNAME.fullmatch(username):
        return [Result(**base, exists=False)]

    try:
        response = await get_with_retry(client, API, params={"url": username}, follow_redirects=False,
                                        headers={"Accept": "application/json", "User-Agent": PANDITE_UA})
        profile = response.json() if response.status_code in (200, 404) else None
    except httpx.HTTPError as exc:
        return [Result(**base, exists=None, error=f"API dev.to : {type(exc).__name__}")]
    except ValueError:
        profile = None

    if isinstance(profile, dict):
        if response.status_code == 404 and profile.get("error") == "not found":
            return [Result(**base, exists=False)]
        if response.status_code == 200 and profile.get("username") == username and profile.get("type_of") == "user":
            data = {"username": username, "full_name": profile.get("name"), "bio": profile.get("summary"),
                    "created": profile.get("joined_at"), "location": profile.get("location"),
                    "website": profile.get("website_url"), "avatar": profile.get("profile_image"),
                    "github_username": profile.get("github_username"), "twitter_username": profile.get("twitter_username")}
            return [Result(**base, exists=True, url=f"https://dev.to/{username}",
                           data={k: v for k, v in data.items() if v not in (None, "")},
                           pivots=linked_pivots(profile, username))]
    return [Result(**base, exists=None, error=f"Réponse dev.to inattendue (HTTP {response.status_code})")]

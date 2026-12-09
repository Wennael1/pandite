"""Profils publics via l'AppView de Bluesky."""
import re

import httpx

from app.core.http import PANDITE_UA, get_with_retry
from app.core.inputs import DOMAIN_RE
from app.core.models import InputType, Query, Result
from app.core.registry import module

API = "https://public.api.bsky.app/xrpc/app.bsky.actor.getProfile"
LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")


@module(name="bluesky", inputs={InputType.USERNAME}, timeout=18, description="Profil public Bluesky")
async def run(query: Query, client: httpx.AsyncClient) -> list[Result]:
    username = query.value.lower()
    handle = f"{username}.bsky.social" if LABEL.fullmatch(username) else username
    base = dict(module="bluesky", platform="Bluesky", domain="bsky.app")
    if not DOMAIN_RE.fullmatch(handle):
        return [Result(**base, exists=False)]

    try:
        response = await get_with_retry(client, API, params={"actor": handle}, timeout=7,
                                        headers={"User-Agent": PANDITE_UA}, follow_redirects=False)
        profile = response.json() if response.status_code in (200, 400) else None
    except httpx.HTTPError as exc:
        return [Result(**base, exists=None, error=f"AppView Bluesky : {type(exc).__name__}")]
    except ValueError:
        profile = None

    if isinstance(profile, dict):
        if (response.status_code == 400 and profile.get("error") == "InvalidRequest"
                and profile.get("message") == "Profile not found"):
            return [Result(**base, exists=False)]
        did = profile.get("did")
        if (response.status_code == 200 and profile.get("handle") == handle
                and isinstance(did, str) and did.startswith("did:")):
            data = {"username": username, "handle": handle, "did": did, "created": profile.get("createdAt"),
                    "followers_count": profile.get("followersCount"), "avatar": profile.get("avatar"),
                    "full_name": profile.get("displayName")}
            return [Result(**base, exists=True, url=f"https://bsky.app/profile/{handle}",
                           data={k: v for k, v in data.items() if v is not None})]
    return [Result(**base, exists=None, error=f"Réponse AppView Bluesky inattendue (HTTP {response.status_code})")]

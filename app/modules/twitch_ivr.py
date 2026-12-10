"""Compte Twitch via l'API publique ivr.fi (service communautaire, sans clé).

GET https://api.ivr.fi/v2/twitch/user?login=<pseudo> (testé le 2026-12-09) : liste de comptes
[{"banned", "displayName", "login", "id", "bio", "followers", "logo", "createdAt", "updatedAt",
"roles": {"isAffiliate", "isPartner", "isStaff"}, ...}] ; inconnu -> []. Pseudo invalide -> 400
(motif ^[A-Za-z\\d]\\w{0,24}$). Insensible à la casse.

Le GraphQL interne de Twitch (Client-ID du site) reste écarté ; WhatsMyName passe par twitchtracker.com.
Ce module ajoute la date de création, l'ID, la bio et l'état « suspendu » (compte banni).
"""
import re

import httpx

from app.core.http import PANDITE_UA, get_with_retry
from app.core.models import InputType, Query, Result
from app.core.registry import module

API = "https://api.ivr.fi/v2/twitch/user"
LOGIN = re.compile(r"[A-Za-z0-9]\w{0,24}", re.ASCII)
HEADERS = {"Accept": "application/json", "User-Agent": PANDITE_UA}


@module(name="twitch_ivr", inputs={InputType.USERNAME}, timeout=18, description="Compte Twitch (API ivr.fi)")
async def run(query: Query, client: httpx.AsyncClient) -> list[Result]:
    login = query.value.lstrip("@").lower()
    base = dict(module="twitch_ivr", platform="Twitch", domain="twitch.tv")
    if not LOGIN.fullmatch(login):
        return [Result(**base, exists=False)]
    try:
        response = await get_with_retry(client, API, params={"login": login}, headers=HEADERS, follow_redirects=False)
        users = response.json() if response.status_code == 200 else None
    except httpx.HTTPError as exc:
        return [Result(**base, exists=None, error=f"API ivr.fi : {type(exc).__name__}")]
    except ValueError:
        users = None
    if not isinstance(users, list):
        return [Result(**base, exists=None, error=f"Réponse ivr.fi inattendue (HTTP {response.status_code})")]
    user = next((u for u in users if isinstance(u, dict) and u.get("login") == login), None)
    if user is None:
        return [Result(**base, exists=False)]
    roles = user.get("roles") if isinstance(user.get("roles"), dict) else {}
    data = {"username": login, "display_name": user.get("displayName"), "twitch_id": user.get("id"),
            "created": user.get("createdAt"), "bio": user.get("bio"), "avatar": user.get("logo"),
            "followers": user.get("followers"),
            "banned": True if user.get("banned") else None,
            "partner": True if roles.get("isPartner") else None, "affiliate": True if roles.get("isAffiliate") else None}
    return [Result(**base, exists=True, url=f"https://www.twitch.tv/{login}", evidence_url=f"{API}?login={login}",
                   data={k: v for k, v in data.items() if v not in (None, "")})]

"""Profil public Codeberg (API Forgejo, sans jeton).

GET https://codeberg.org/api/v1/users/<pseudo> (testé le 2026-12-09) : {"id", "login", "full_name",
"email" (adresse masquée <login>@noreply.codeberg.org), "avatar_url", "html_url", "created", "location",
"website", "description", "pronouns", "followers_count", ...} ; inconnu -> 404
{"message": "user redirect does not exist [name: …]"}. Insensible à la casse.

WhatsMyName couvre l'existence ; ce module ajoute la date de création, la bio et le site déclaré.
"""
import re

import httpx

from app.core.http import PANDITE_UA, get_with_retry
from app.core.models import InputType, Query, Result
from app.core.registry import module

API = "https://codeberg.org/api/v1/users"
USERNAME = re.compile(r"[A-Za-z0-9_.-]{1,40}")
HEADERS = {"Accept": "application/json", "User-Agent": PANDITE_UA}


@module(name="codeberg", inputs={InputType.USERNAME}, timeout=18, description="Profil public Codeberg")
async def run(query: Query, client: httpx.AsyncClient) -> list[Result]:
    username = query.value.lstrip("@")
    base = dict(module="codeberg", platform="Codeberg", domain="codeberg.org")
    if not USERNAME.fullmatch(username):
        return [Result(**base, exists=False)]
    try:
        response = await get_with_retry(client, f"{API}/{username}", headers=HEADERS, follow_redirects=False)
        profile = response.json() if response.status_code in (200, 404) else None
    except httpx.HTTPError as exc:
        return [Result(**base, exists=None, error=f"API Codeberg : {type(exc).__name__}")]
    except ValueError:
        profile = None
    if isinstance(profile, dict):
        if response.status_code == 404 and "does not exist" in str(profile.get("message")):
            return [Result(**base, exists=False)]
        login = profile.get("login")
        if response.status_code == 200 and isinstance(login, str) and login.lower() == username.lower():
            data = {"username": login, "user_id": profile.get("id"), "full_name": profile.get("full_name"), "created": profile.get("created"),
                    "location": profile.get("location"), "website": profile.get("website"),
                    "bio": profile.get("description"), "pronouns": profile.get("pronouns"),
                    "avatar": profile.get("avatar_url"), "followers": profile.get("followers_count")}
            return [Result(**base, exists=True, url=f"https://codeberg.org/{login}", evidence_url=f"{API}/{login}",
                           data={k: v for k, v in data.items() if v not in (None, "")})]
    return [Result(**base, exists=None, error=f"Réponse Codeberg inattendue (HTTP {response.status_code})")]

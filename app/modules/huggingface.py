"""Profil public Hugging Face (API du Hub, sans jeton).

GET https://huggingface.co/api/users/<pseudo>/overview (testé le 2026-12-09) : {"_id", "user", "fullname",
"type": "user", "avatarUrl", "details" (bio), "createdAt", "numModels", "numDatasets", "numSpaces",
"numFollowers", "orgs": [{"name", "fullname"}], ...} ; inconnu ou organisation -> 404
{"error": "This user does not exist"} ; casse différente -> 307 vers le pseudo exact.

WhatsMyName couvre l'existence (page HTML) ; ce module ajoute la date de création, la bio et les
organisations.
"""
import re

import httpx

from app.core.http import PANDITE_UA, get_with_retry
from app.core.models import InputType, Query, Result
from app.core.registry import module

API = "https://huggingface.co/api/users"
USERNAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,95}")
HEADERS = {"Accept": "application/json", "User-Agent": PANDITE_UA}
MAX_ORGS = 15


@module(name="huggingface", inputs={InputType.USERNAME}, timeout=18, description="Profil public Hugging Face")
async def run(query: Query, client: httpx.AsyncClient) -> list[Result]:
    username = query.value.lstrip("@")
    base = dict(module="huggingface", platform="Hugging Face", domain="huggingface.co")
    if not USERNAME.fullmatch(username):
        return [Result(**base, exists=False)]
    url = f"{API}/{username}/overview"
    try:
        response = await get_with_retry(client, url, headers=HEADERS, follow_redirects=False)
        if response.status_code in (301, 302, 307, 308):
            # seule une redirection vers le même pseudo (autre casse) est suivie
            target = response.headers.get("location", "")
            if target.lower() != f"/api/users/{username.lower()}/overview":
                return [Result(**base, exists=None, error="Hugging Face : redirection inattendue")]
            url = f"https://huggingface.co{target}"
            response = await get_with_retry(client, url, headers=HEADERS, follow_redirects=False)
        profile = response.json() if response.status_code in (200, 404) else None
    except httpx.HTTPError as exc:
        return [Result(**base, exists=None, error=f"API Hugging Face : {type(exc).__name__}")]
    except ValueError:
        profile = None
    if isinstance(profile, dict):
        if response.status_code == 404 and profile.get("error") == "This user does not exist":
            return [Result(**base, exists=False)]
        login = profile.get("user")
        if (response.status_code == 200 and profile.get("type") == "user" and isinstance(login, str)
                and login.lower() == username.lower()):
            orgs = [o["name"] for o in profile.get("orgs") or [] if isinstance(o, dict) and isinstance(o.get("name"), str)]
            data = {"username": login, "full_name": profile.get("fullname"), "created": profile.get("createdAt"),
                    "bio": profile.get("details"), "avatar": profile.get("avatarUrl"),
                    "models": profile.get("numModels"), "datasets": profile.get("numDatasets"),
                    "spaces": profile.get("numSpaces"), "organizations": orgs[:MAX_ORGS] or None}
            return [Result(**base, exists=True, url=f"https://huggingface.co/{login}", evidence_url=url,
                           data={k: v for k, v in data.items() if v not in (None, "")})]
    return [Result(**base, exists=None, error=f"Réponse Hugging Face inattendue (HTTP {response.status_code})")]

"""Profil public GitLab.com (API v4, sans jeton).

GET https://gitlab.com/api/v4/users?username=<pseudo> (testé le 2026-12-09) :
[{"id", "username", "public_email", "name", "state", "locked", "avatar_url", "web_url"}] ; inconnu -> [].
Le détail /api/v4/users/:id (date de création, liens) exige désormais un jeton : 403 sans lui.

WhatsMyName interroge déjà ce point d'accès pour l'existence ; ce module ajoute le nom affiché,
l'email public (pivot) et l'empreinte Gravatar de l'avatar : quand GitLab sert l'avatar par défaut
(secure.gravatar.com/avatar/<sha256>), elle est calculée depuis l'email du compte et sert de
confirmation forte face à l'email cherché (investigation.confirm, data.gravatar_hash).
"""
import re

import httpx

from app.core.avatars import gravatar_hash
from app.core.http import PANDITE_UA, get_with_retry
from app.core.models import InputType, Pivot, Query, Result
from app.core.registry import module

API = "https://gitlab.com/api/v4/users"
USERNAME = re.compile(r"[A-Za-z0-9_.][A-Za-z0-9_.-]{0,254}")
EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[A-Za-z]{2,}")
HEADERS = {"Accept": "application/json", "User-Agent": PANDITE_UA}


@module(name="gitlab", inputs={InputType.USERNAME}, timeout=18, description="Profil public GitLab.com")
async def run(query: Query, client: httpx.AsyncClient) -> list[Result]:
    username = query.value.lstrip("@")
    base = dict(module="gitlab", platform="GitLab", domain="gitlab.com")
    if not USERNAME.fullmatch(username):
        return [Result(**base, exists=False)]
    try:
        response = await get_with_retry(client, API, params={"username": username}, headers=HEADERS,
                                        follow_redirects=False)
        users = response.json() if response.status_code == 200 else None
    except httpx.HTTPError as exc:
        return [Result(**base, exists=None, error=f"API GitLab : {type(exc).__name__}")]
    except ValueError:
        users = None
    if not isinstance(users, list):
        return [Result(**base, exists=None, error=f"Réponse GitLab inattendue (HTTP {response.status_code})")]
    user = next((u for u in users if isinstance(u, dict) and isinstance(u.get("username"), str)
                 and u["username"].lower() == username.lower()), None)
    if user is None:
        return [Result(**base, exists=False)]

    login = user["username"]
    email = user.get("public_email") if isinstance(user.get("public_email"), str) else ""
    data = {"username": login, "user_id": user.get("id"), "full_name": user.get("name") or None, "state": user.get("state"),
            "avatar": user.get("avatar_url") or None, "public_email": email or None,
            "gravatar_hash": gravatar_hash(user.get("avatar_url"))}
    pivots = ([Pivot(type=InputType.EMAIL, value=email.lower(), source=f"GitLab : email public de {login}")]
              if EMAIL.fullmatch(email) else [])
    return [Result(**base, exists=True, url=f"https://gitlab.com/{login}",
                   evidence_url=f"{API}?username={login}",
                   data={k: v for k, v in data.items() if v is not None}, pivots=pivots)]

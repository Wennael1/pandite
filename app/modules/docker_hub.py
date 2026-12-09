"""Profil utilisateur Docker Hub et première page de ses dépôts publics."""
import re
from urllib.parse import urljoin, urlsplit

import httpx

from app.core.http import PANDITE_UA, get_with_retry
from app.core.models import InputType, Query, Result
from app.core.registry import module

API = "https://hub.docker.com/v2"
USERNAME = re.compile(r"[a-z0-9][a-z0-9_-]*")
HEADERS = {"Accept": "application/json", "User-Agent": PANDITE_UA}
PAGE_SIZE = 25
GRAVATAR_PATH = re.compile(r"/avatar/([0-9a-f]{32}|[0-9a-f]{64})")


def gravatar_hash(url) -> str | None:
    """Empreinte de l'email du compte, lue dans l'URL Gravatar renvoyée par Docker Hub."""
    if not isinstance(url, str) or not url:
        return None
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.hostname not in ("www.gravatar.com", "gravatar.com", "secure.gravatar.com"):
        return None
    match = GRAVATAR_PATH.fullmatch(parts.path)
    return match.group(1) if match else None


async def repositories(client: httpx.AsyncClient, username: str) -> dict:
    try:
        response = await get_with_retry(client, f"{API}/repositories/{username}/", headers=HEADERS,
                                        params={"page_size": PAGE_SIZE}, follow_redirects=False)
        response.raise_for_status()
        page = response.json()
        if (not isinstance(page, dict) or type(page.get("count")) is not int
                or not isinstance(page.get("results"), list)):
            raise ValueError("page de dépôts inattendue")
        return {"repository_count": page["count"],
                "repositories": [repo["name"] for repo in page["results"]
                                 if isinstance(repo, dict) and isinstance(repo.get("name"), str)],
                "repositories_truncated": bool(page.get("next"))}
    except httpx.HTTPStatusError as exc:
        return {"repositories_error": f"HTTP {exc.response.status_code}"}
    except (httpx.HTTPError, ValueError) as exc:
        return {"repositories_error": type(exc).__name__}


@module(name="docker_hub", inputs={InputType.USERNAME}, timeout=32, description="Profil utilisateur Docker Hub")
async def run(query: Query, client: httpx.AsyncClient) -> list[Result]:
    username = query.value.lower()
    base = dict(module="docker_hub", platform="Docker Hub", domain="hub.docker.com")
    if not USERNAME.fullmatch(username):
        return [Result(**base, exists=False)]

    url = f"{API}/users/{username}/"
    try:
        response = await get_with_retry(client, url, headers=HEADERS, follow_redirects=False)
        location = response.headers.get("location")
        # Docker Hub redirige un namespace d'organisation vers /v2/orgs/…
        if (response.status_code == 308 and location
                and urljoin(url, location).rstrip("/") == f"{API}/orgs/{username}"):
            return [Result(**base, exists=False)]
        profile = response.json() if response.status_code in (200, 404) else None
    except httpx.HTTPError as exc:
        return [Result(**base, exists=None, error=f"Docker Hub : {type(exc).__name__}")]
    except ValueError:
        profile = None

    if isinstance(profile, dict):
        if response.status_code == 404 and profile.get("message") == "User not found":
            return [Result(**base, exists=False)]
        if response.status_code == 200 and profile.get("username") == username and profile.get("type") == "User":
            data = {"username": username, "full_name": profile.get("full_name") or None,
                    "created": profile.get("date_joined"), "website": profile.get("profile_url") or None,
                    "location": profile.get("location") or None, "company": profile.get("company") or None,
                    # comparée à l'empreinte de l'email cherché lors de la confirmation (investigation.py)
                    "gravatar_hash": gravatar_hash(profile.get("gravatar_url"))}
            data.update(await repositories(client, username))
            return [Result(**base, exists=True, url=f"https://hub.docker.com/u/{username}",
                           data={k: v for k, v in data.items() if v is not None})]
    return [Result(**base, exists=None, error=f"Réponse Docker Hub inattendue (HTTP {response.status_code})")]

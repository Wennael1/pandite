"""WebFinger et profils locaux publics Mastodon.

PANDITE_MASTODON_INSTANCES configure jusqu'à cinq domaines séparés par des virgules.
"""
import asyncio
import os
import re
from html.parser import HTMLParser

import httpx

from app.core.http import PANDITE_UA, get_with_retry
from app.core.id_dates import mastodon_created_at
from app.core.inputs import DOMAIN_RE
from app.core.models import InputType, Query, Result
from app.core.registry import module

DEFAULT_INSTANCES = ("mastodon.social", "mstdn.social", "fosstodon.org")
USERNAME = re.compile(r"[a-z0-9_]+", re.I | re.ASCII)


def instances() -> list[str]:
    configured = os.getenv("PANDITE_MASTODON_INSTANCES", ",".join(DEFAULT_INSTANCES))
    hosts = (value.strip().lower() for value in configured.split(","))
    return list(dict.fromkeys(host for host in hosts if DOMAIN_RE.fullmatch(host)))[:5]


class VerifiedLinks(HTMLParser):
    def __init__(self):
        super().__init__()
        self.urls: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag != "a":
            return
        attrs = dict(attrs)
        href = attrs.get("href") or ""
        if "me" in (attrs.get("rel") or "").lower().split() and href.startswith(("https://", "http://")):
            self.urls.append(href)


def verified_links(fields: list) -> list[str]:
    links = VerifiedLinks()
    for field in fields:
        if isinstance(field, dict) and field.get("verified_at") and isinstance(field.get("value"), str):
            links.feed(field["value"])
            links.close()
            links.reset()
    return list(dict.fromkeys(links.urls))


async def inspect_instance(client: httpx.AsyncClient, host: str, username: str) -> Result:
    base = dict(module="mastodon", platform=f"Mastodon ({host})", domain=host)
    subject = f"acct:{username}@{host}"
    try:
        response = await get_with_retry(client, f"https://{host}/.well-known/webfinger",
                                        params={"resource": subject}, timeout=5, follow_redirects=False,
                                        headers={"Accept": "application/jrd+json", "User-Agent": PANDITE_UA})
        if response.status_code == 404:
            return Result(**base, exists=False)
        response.raise_for_status()
        finger = response.json()
        if not isinstance(finger, dict) or str(finger.get("subject")).lower() != subject.lower():
            raise ValueError("sujet WebFinger inattendu")
        links = finger.get("links")
        if not isinstance(links, list):
            raise ValueError("liens WebFinger manquants")
        actor = next((link["href"] for link in links if isinstance(link, dict) and link.get("rel") == "self"
                      and link.get("type") == "application/activity+json"
                      and isinstance(link.get("href"), str) and link["href"].startswith("https://")), None)
        if not actor:
            raise ValueError("acteur ActivityPub manquant")
    except httpx.HTTPStatusError as exc:
        return Result(**base, exists=None, error=f"WebFinger : HTTP {exc.response.status_code}")
    except httpx.HTTPError as exc:
        return Result(**base, exists=None, error=f"WebFinger : {type(exc).__name__}")
    except ValueError as exc:
        return Result(**base, exists=None, error=f"Réponse WebFinger inattendue ({type(exc).__name__})")

    result = Result(**base, exists=True, url=f"https://{host}/@{username}",
                    data={"username": username, "handle": f"@{username}@{host}"})
    try:
        response = await get_with_retry(client, f"https://{host}/api/v1/accounts/lookup",
                                        params={"acct": username}, timeout=5, follow_redirects=False,
                                        headers={"Accept": "application/json", "User-Agent": PANDITE_UA})
        response.raise_for_status()
        profile = response.json()
        if not isinstance(profile, dict) or profile.get("uri") != actor:
            raise ValueError("acteur du profil inattendu")
    except httpx.HTTPStatusError as exc:
        result.data["profile_error"] = f"Profil Mastodon : HTTP {exc.response.status_code}"
        return result
    except (httpx.HTTPError, ValueError) as exc:
        result.data["profile_error"] = f"Profil Mastodon : {type(exc).__name__}"
        return result

    fields = profile.get("fields")
    data = {"user_id": profile.get("id"), "created": profile.get("created_at"), "full_name": profile.get("display_name"),
            "avatar": profile.get("avatar_static"), "verified_links": verified_links(fields) if isinstance(fields, list) else []}
    # l'API arrondit created_at au jour ; l'ID (snowflake) donne l'heure exacte de création
    exact = mastodon_created_at(profile.get("id"))
    if exact and isinstance(data["created"], str) and data["created"].startswith(exact.date().isoformat()):
        data["created_exact"] = exact.isoformat(timespec="seconds")
    result.data.update({k: v for k, v in data.items() if v is not None})
    return result


@module(name="mastodon", inputs={InputType.USERNAME}, timeout=23, description="Profils Mastodon publics via WebFinger")
async def run(query: Query, client: httpx.AsyncClient) -> list[Result]:
    username = query.value.lower()
    if not USERNAME.fullmatch(username):
        return [Result(module="mastodon", platform="Mastodon", exists=False)]
    return await asyncio.gather(*(inspect_instance(client, host, username) for host in instances()))

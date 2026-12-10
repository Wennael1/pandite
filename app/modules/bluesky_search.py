"""Nom + prénom -> comptes Bluesky dont le nom affiché ou le pseudo porte ce nom (searchActors, AppView publique).

La recherche de l'AppView est floue (un nom connu renvoie surtout des comptes qui le citent dans leur bio) :
seuls les comptes dont le nom affiché ou le pseudo contient le prénom ET le nom sont gardés. Un homonyme reste
toujours possible : chaque compte est « possible », et seul un nom affiché identique est proposé comme pivot.
"""
from __future__ import annotations

from urllib.parse import quote

import httpx

from app.core.http import PANDITE_UA, get_with_retry
from app.core.models import InputType, Pivot, Query, Result
from app.core.names import normalize, split_name
from app.core.registry import module

NAME = "bluesky_search"
API = "https://public.api.bsky.app/xrpc/app.bsky.actor.searchActors"
LIMIT = 25  # comptes demandés à l'AppView
MAX_RESULTS = 10
PLATFORM = "Bluesky"
BASE = dict(module=NAME, domain="bsky.app")


def _compact(text: str | None) -> str:
    return normalize(text).replace(" ", "").replace("'", "")


def match(full_name: str, actor: dict) -> str | None:
    """« exact » (nom affiché identique), « nom » / « pseudo » (prénom et nom présents), sinon None."""
    display, handle = actor.get("displayName"), str(actor.get("handle") or "")
    if normalize(display) and normalize(display) == normalize(full_name):
        return "exact"
    label = _compact(handle.split(".", 1)[0])
    for given, surname in split_name(full_name):
        parts = [_compact(given), _compact(surname)]
        if not all(parts):
            continue
        if all(p in _compact(display) for p in parts):
            return "nom"
        if all(p in label for p in parts):
            return "pseudo"
    return None


@module(name=NAME, inputs={InputType.NAME}, timeout=15,
        description="Nom + prénom : comptes Bluesky au même nom (recherche publique searchActors)")
async def run(query: Query, client: httpx.AsyncClient) -> list[Result]:
    full = query.value
    search_url = f"https://bsky.app/search?q={quote(full)}"
    if not split_name(full):
        return [Result(**BASE, platform=PLATFORM, exists=None, url=search_url,
                       error="prénom + nom requis pour la recherche Bluesky")]
    try:
        response = await get_with_retry(client, API, params={"q": full, "limit": str(LIMIT)}, timeout=7,
                                        headers={"Accept": "application/json", "User-Agent": PANDITE_UA},
                                        follow_redirects=False)
        payload = response.json() if response.status_code == 200 else None
    except httpx.HTTPError as exc:
        return [Result(**BASE, platform=PLATFORM, exists=None, error=f"AppView Bluesky : {type(exc).__name__}")]
    except ValueError:
        payload = None
    actors = payload.get("actors") if isinstance(payload, dict) else None
    if not isinstance(actors, list):
        return [Result(**BASE, platform=PLATFORM, exists=None,
                       error=f"Réponse AppView Bluesky inattendue (HTTP {response.status_code})")]

    keyword = normalize(query.keyword)
    found = []
    for actor in actors:
        if not isinstance(actor, dict) or not isinstance(actor.get("handle"), str):
            continue
        if not str(actor.get("did") or "").startswith("did:") or not (level := match(full, actor)):
            continue
        handle = actor["handle"].lower()
        bio = actor.get("description") if isinstance(actor.get("description"), str) else None
        data = {"kind": "name_candidate", "username": handle, "handle": handle, "did": actor["did"],
                "full_name": actor.get("displayName") or None, "avatar": actor.get("avatar"),
                "created": actor.get("createdAt"), "bio": bio[:300] if bio else None,
                "name_match": {"exact": "nom affiché identique", "nom": "prénom et nom dans le nom affiché",
                               "pseudo": "prénom et nom dans le pseudo"}[level]}
        if keyword and bio:
            data["keyword_in_bio"] = keyword in normalize(bio)
        pivots = []
        if level == "exact" and handle.endswith(".bsky.social"):
            pivots.append(Pivot(type=InputType.USERNAME, value=handle.removesuffix(".bsky.social"), strong=False,
                                source=f"Bluesky : compte au nom de {full}"))
        found.append((level != "exact", not data.get("keyword_in_bio"), Result(
            **BASE, platform=f"{PLATFORM} : {handle}", exists=True, url=f"https://bsky.app/profile/{handle}",
            data={k: v for k, v in data.items() if v is not None}, pivots=pivots, confirmation="possible",
            confirmation_reason="même nom sur Bluesky : un homonyme reste possible")))
    if not found:
        return [Result(**BASE, platform=PLATFORM, exists=False, url=search_url)]
    found.sort(key=lambda item: item[:2])
    return [r for *_, r in found[:MAX_RESULTS]]

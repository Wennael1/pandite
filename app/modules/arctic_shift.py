"""Historique Reddit public archivé par Arctic Shift (projet d'archive ouvert, sans clé).

Documentation : https://github.com/ArthurHeitmann/arctic_shift/blob/master/api/README.md
- /api/users/search?author=<pseudo> : agrégats du compte (testé le 2026-12-09) :
  {"data": [{"author": "...", "id": "1w72", "_meta": {"earliest_post_at", "earliest_comment_at",
  "last_post_at", "last_comment_at" (horodatages Unix), "num_posts", "num_comments", "total_karma", ...}}]}
  ; pseudo inconnu -> {"data": []}. Correspondance insensible à la casse. Mis à jour peu souvent.
  Réponse intermittente HTTP 422 {"data": null, "error": "Timeout. Maybe slow down a bit"} : nouvel essai.
- /api/users/interactions/subreddits?author=<pseudo>&limit=N : [{"subreddit", "count"}] ; peut expirer
  pour un compte très actif ({"data": null, "error": "Timeout. Maybe slow down a bit"}).

Complète WhatsMyName / Maigret (existence actuelle du profil) : dates de première et dernière activité,
y compris pour un compte devenu inactif, et sous-forums fréquentés.
"""
import asyncio
import re
from datetime import datetime, timezone

import httpx

from app.core.http import PANDITE_UA, get_with_retry
from app.core.models import InputType, Query, Result
from app.core.registry import module

API = "https://arctic-shift.photon-reddit.com/api"
USERNAME = re.compile(r"[A-Za-z0-9_-]{3,20}")
HEADERS = {"Accept": "application/json", "User-Agent": PANDITE_UA}
TOP_SUBREDDITS = 10
RETRIES = 3
RETRY_DELAY = 1.5


def _date(value) -> str | None:
    if type(value) is int and value > 0:
        return datetime.fromtimestamp(value, timezone.utc).date().isoformat()
    return None


def summary(meta: dict) -> dict:
    firsts = [v for v in (meta.get("earliest_post_at"), meta.get("earliest_comment_at")) if type(v) is int and v > 0]
    lasts = [v for v in (meta.get("last_post_at"), meta.get("last_comment_at")) if type(v) is int and v > 0]
    data = {"first_activity": _date(min(firsts)) if firsts else None,
            "last_activity": _date(max(lasts)) if lasts else None}
    for key in ("num_posts", "num_comments", "total_karma"):
        if type(meta.get(key)) is int:
            data[key] = meta[key]
    return data


async def subreddits(client: httpx.AsyncClient, author: str) -> dict:
    try:
        response = await get_with_retry(client, f"{API}/users/interactions/subreddits", headers=HEADERS,
                                        params={"author": author, "limit": TOP_SUBREDDITS}, timeout=12,
                                        follow_redirects=False)
        body = response.json()
        if not isinstance(body, dict) or not isinstance(body.get("data"), list):
            error = body.get("error") if isinstance(body, dict) else None
            return {"subreddits_error": str(error or f"HTTP {response.status_code}")[:80]}
        return {"subreddits": [f"r/{s['subreddit']} ({s['count']})" for s in body["data"]
                               if isinstance(s, dict) and isinstance(s.get("subreddit"), str)
                               and type(s.get("count")) is int]}
    except httpx.HTTPError as exc:
        return {"subreddits_error": type(exc).__name__}
    except ValueError:
        return {"subreddits_error": "réponse inattendue"}


@module(name="arctic_shift", inputs={InputType.USERNAME}, timeout=30,
        description="Historique Reddit public (archive Arctic Shift)")
async def run(query: Query, client: httpx.AsyncClient) -> list[Result]:
    username = query.value.lstrip("@").removeprefix("u/")
    base = dict(module="arctic_shift", platform="Reddit (archive Arctic Shift)", domain="reddit.com")
    if not USERNAME.fullmatch(username):
        return [Result(**base, exists=False)]

    evidence = f"{API}/users/search?author={username}&limit=1"
    body = None
    try:
        for attempt in range(RETRIES):
            # le serveur répond par intermittence 422 {"error": "Timeout. Maybe slow down a bit"}
            if attempt:
                await asyncio.sleep(RETRY_DELAY)
            response = await get_with_retry(client, f"{API}/users/search", headers=HEADERS, timeout=12,
                                            params={"author": username, "limit": 1}, follow_redirects=False)
            body = response.json() if response.status_code in (200, 422) else None
            if response.status_code != 422:
                break
    except httpx.HTTPError as exc:
        return [Result(**base, exists=None, error=f"Arctic Shift : {type(exc).__name__}")]
    except ValueError:
        body = None
    if not isinstance(body, dict) or not isinstance(body.get("data"), list):
        error = body.get("error") if isinstance(body, dict) else None
        return [Result(**base, exists=None,
                       error=f"Arctic Shift : {str(error)[:80] if error else f'HTTP {response.status_code}'}")]

    user = next((u for u in body["data"] if isinstance(u, dict) and isinstance(u.get("author"), str)
                 and u["author"].lower() == username.lower()), None)
    if user is None:
        # absent de l'archive : aucun message public archivé (le compte peut exister sans avoir rien publié)
        return [Result(**base, exists=False, evidence_url=evidence)]
    author = user["author"]
    data = {"username": author, **summary(user.get("_meta") if isinstance(user.get("_meta"), dict) else {})}
    data.update(await subreddits(client, author))
    return [Result(**base, exists=True, url=f"https://www.reddit.com/user/{author}", evidence_url=evidence,
                   data={k: v for k, v in data.items() if v is not None})]

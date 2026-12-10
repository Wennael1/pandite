"""Email -> compte GitHub, via les commits publics signés avec cette adresse (API search/commits).

- author.login présent : GitHub a rattaché l'email à ce compte -> source directe + pivot fort ;
- seulement un nom d'auteur : simple info « nom déclaré dans des commits (non vérifié) » ;
- limite sans token : 10 recherches / minute pour TOUT le serveur (quota partagé) ; avec le token GitHub
  du visiteur (« Mes comptes »), son propre quota. Résultat mis en cache 24 h.
Testé le 2026-11-30 : torvalds@linux-foundation.org -> torvalds ; adresse inventée -> 0 commit.
"""
from __future__ import annotations

import hashlib

import httpx

from app.core import store
from app.core.models import InputType, Pivot, Query, Result
from app.core.registry import module
from app.core.sessions import current_session

API = "https://api.github.com/search/commits"
CACHE_TTL = 24 * 3600


async def _search(email: str, client: httpx.AsyncClient) -> dict | None:
    """Réponse brute utile ({"total", "logins", "names"}) ou None si quota atteint."""
    session = current_session()
    token = session.key("github") if session else None
    # Une déconnexion ou un changement de jeton ne réutilise pas les réponses du jeton précédent.
    key = f"{hashlib.sha256(token.encode()).hexdigest()}:{email}" if token else email
    cached = await store.cache_get("github_email", key)
    if cached is not None:
        return cached
    quota = (f"github_search:{session.sid}", 30) if token else ("github_search", 10)
    if not await store.take_quota(quota[0], quota[1], 60):
        return None
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "pandite"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    r = await client.get(API, params={"q": f"author-email:{email} is:public", "per_page": 5}, headers=headers,
                         timeout=12)
    if r.status_code in (403, 429):
        return None
    r.raise_for_status()
    d = r.json()
    repositories = [(item, item.get("repository") or {}) for item in d.get("items") or []]
    items = [item for item, repo in repositories if repo.get("private") is False
             and repo.get("visibility", "public") == "public"]
    out = {
        "total": len(items),
        "logins": sorted({(i.get("author") or {}).get("login") for i in items} - {None}),
        "names": sorted({((i.get("commit") or {}).get("author") or {}).get("name") for i in items} - {None, ""}),
        "ids": {author["login"]: author["id"] for i in items if (author := i.get("author"))
                and author.get("login") and type(author.get("id")) is int},
    }
    await store.cache_set("github_email", key, out, CACHE_TTL)
    return out


@module(name="github_email", inputs={InputType.EMAIL}, timeout=20, account="github", account_optional=True,
        description="Compte GitHub lié à l'email (commits publics)")
async def run(query: Query, client: httpx.AsyncClient) -> list[Result]:
    evidence = str(httpx.URL(API, params={"q": f"author-email:{query.value} is:public", "per_page": 5}))
    base = dict(module="github_email", platform="GitHub", domain="github.com", evidence_url=evidence)
    found = await _search(query.value, client)
    if found is None:
        return [Result(**base, exists=None, status_detail="quota",
                       error="limite GitHub atteinte (10 recherches/min sans token) : ajoutez un token dans « Mes comptes »")]
    if found["logins"]:
        return [Result(**base, exists=True, url=f"https://github.com/{login}",
                       data={"username": login, "github_id": found.get("ids", {}).get(login),
                             "commits_with_this_email": found["total"],
                             "commit_author_names": found["names"]},
                       pivots=[Pivot(type=InputType.USERNAME, value=login, source="GitHub : auteur des commits de cet email",
                                     domain="github.com")])
                for login in found["logins"]]
    if found["names"]:
        # info seulement : nom tapé dans la configuration git, sans compte GitHub rattaché (non vérifié)
        return [Result(module="github_email", platform="GitHub : nom dans des commits", domain="github.com",
                       exists=True, category="info", evidence_url=evidence,
                       data={"commit_author_names": found["names"], "commits_with_this_email": found["total"],
                             "note": "nom déclaré dans la configuration git, non vérifié"})]
    return [Result(**base, exists=False)]

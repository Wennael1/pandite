"""Domaine -> rang de popularité Tranco (classement académique du top 1 million, agrégé de plusieurs listes).

GET https://tranco-list.eu/api/ranks/domain/<domaine> (sans clé) : {"ranks": [{"date", "rank"}…], "domain"}
sur ~30 jours, du plus récent au plus ancien ; ranks vide = hors du top 1 million.
Tranco classe les domaines enregistrables : www.python.org -> [] alors que python.org est classé
(observé le 2026-12-09) ; on interroge donc le domaine enregistrable.
Limite : deux requêtes rapprochées -> HTTP 429 (page nginx, observé) ; une relance après Retry-After
éventuel, sinon « inconnu ».
Un site personnel n'y figure presque jamais : « absent » n'est pas un signal, un rang élevé indique un site
connu (une marque, pas une personne).
"""
from __future__ import annotations

import httpx

from app.core import store
from app.core.domains import registrable_domain
from app.core.http import PANDITE_UA, get_with_retry
from app.core.models import InputType, Query, Result
from app.core.registry import module

API = "https://tranco-list.eu/api/ranks/domain/{domain}"
HEADERS = {"Accept": "application/json", "User-Agent": PANDITE_UA}
TTL = 24 * 3600


def parse(d: dict) -> dict:
    ranks = [r for r in d.get("ranks") or [] if isinstance(r.get("rank"), int)]
    if not ranks:
        return {}
    ranks.sort(key=lambda r: r["date"], reverse=True)
    latest = ranks[0]
    best = min(ranks, key=lambda r: r["rank"])
    return {"rang": latest["rank"], "date": latest["date"], "meilleur_rang": best["rank"],
            "periode": f"{ranks[-1]['date']} → {latest['date']}", "jours_classes": len(ranks)}


@module(name="tranco", inputs={InputType.DOMAIN}, timeout=20,
        description="Popularité du domaine : rang Tranco (top 1 million)")
async def run(query: Query, client: httpx.AsyncClient) -> list[Result]:
    domain = registrable_domain(query.value)
    base = dict(module="tranco", platform=f"Tranco {domain}", domain="tranco-list.eu", category="info",
                url=API.format(domain=domain))
    d = await store.cache_get("tranco", domain)
    if d is None:
        try:
            r = await get_with_retry(client, API.format(domain=domain), timeout=15, headers=HEADERS)
        except httpx.HTTPError as e:
            return [Result(**base, exists=None, error=f"Tranco injoignable ({type(e).__name__})")]
        if r.status_code == 429:
            return [Result(**base, exists=None, error="Tranco : quota dépassé (HTTP 429)")]
        try:
            d = r.json() if r.status_code == 200 else None
        except ValueError:
            d = None
        if not isinstance(d, dict) or "ranks" not in d:
            return [Result(**base, exists=None, error=f"Tranco : HTTP {r.status_code}, réponse inattendue")]
        await store.cache_set("tranco", domain, d, TTL)
    data = parse(d)
    if not data:
        return [Result(**base, exists=False, data={"domain": domain, "note": "hors du top 1 million Tranco"})]
    return [Result(**base, exists=True, data={"domain": domain, **data})]

"""IP -> GreyNoise Community : l'IP balaie-t-elle Internet (bruit de fond, scanners, robots) ?

GET https://api.greynoise.io/v3/community/<IP> (sans clé) :
- 200 : vue par les capteurs GreyNoise : noise, riot (service connu et bénin), classification
  (benign / malicious / unknown), name, last_seen, link (fiche publique) ;
- 404 + JSON « IP not observed scanning the internet. » : jamais vue, c'est une réponse, pas une erreur ;
- 400 : adresse non routable.
Quota sans clé très bas : 25 requêtes, remis à zéro environ une fois par semaine (x-ratelimit-reset
observé le 2026-12-09) : réponses gardées 7 jours en cache.
Testé le 2026-12-09 : 192.42.116.99 (sortie Tor, noise, malicious), 8.8.8.8 et 1.1.1.1 (jamais vues).
"""
from __future__ import annotations

import ipaddress

import httpx

from app.core import store
from app.core.http import PANDITE_UA, get_with_retry
from app.core.models import InputType, Query, Result
from app.core.registry import module

API = "https://api.greynoise.io/v3/community/{ip}"
HEADERS = {"Accept": "application/json", "User-Agent": PANDITE_UA}
TTL = 7 * 86400


def parse(d: dict) -> dict:
    data = {k: d[k] for k in ("noise", "riot", "classification", "name", "last_seen") if d.get(k) not in (None, "")}
    if d.get("noise"):
        data["lecture"] = "IP vue en train de balayer Internet (scanner, robot, machine compromise ou sortie VPN/Tor)"
    elif d.get("riot"):
        data["lecture"] = "service connu et légitime (RIOT) : trafic attendu, pas un attaquant"
    return data


@module(name="greynoise", inputs={InputType.IP}, timeout=20,
        description="GreyNoise Community : l'IP balaie-t-elle Internet ? (bruit de fond, scanners)")
async def run(query: Query, client: httpx.AsyncClient) -> list[Result]:
    ip = query.value
    base = dict(module="greynoise", platform=f"GreyNoise {ip}", domain="greynoise.io", category="info",
                url=f"https://viz.greynoise.io/ip/{ip}")
    if not ipaddress.ip_address(ip).is_global:
        return [Result(**base, exists=None, error="adresse privée ou réservée : non routable")]
    cached = await store.cache_get("greynoise", ip)
    if cached is None:
        try:
            r = await get_with_retry(client, API.format(ip=ip), timeout=15, headers=HEADERS)
        except httpx.HTTPError as e:
            return [Result(**base, exists=None, error=f"GreyNoise injoignable ({type(e).__name__})")]
        if r.status_code == 429:
            return [Result(**base, exists=None, error="GreyNoise : quota hebdomadaire sans clé dépassé (HTTP 429)")]
        try:
            d = r.json()
        except ValueError:
            return [Result(**base, exists=None, error=f"GreyNoise : HTTP {r.status_code}, réponse non JSON")]
        if r.status_code not in (200, 404) or not isinstance(d, dict) or "noise" not in d:
            msg = d.get("message") or d.get("error") if isinstance(d, dict) else None
            return [Result(**base, exists=None, error=f"GreyNoise : HTTP {r.status_code} {msg or ''}".strip())]
        cached = {"status": r.status_code, "body": d}
        await store.cache_set("greynoise", ip, cached, TTL)
    d = cached["body"]
    if cached["status"] == 404:  # « IP not observed scanning the internet. »
        return [Result(**base, exists=False, data={"vue": "jamais observée par les capteurs GreyNoise",
                                                   "message": d.get("message")})]
    return [Result(**base, exists=True, data=parse(d))]

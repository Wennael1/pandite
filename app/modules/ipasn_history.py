"""IP -> ASN et préfixe annonçant l'IP, jour par jour, sur les ~100 derniers jours (CIRCL IP ASN History).

POST https://ipasnhistory.circl.lu/ip {"ip", "source": "caida", "address_family": "v4"|"v6", "first": "AAAA-MM-JJ"}
-> response {"<date>T…": {"asn", "prefix", "source"}} (un relevé par jour). ASN « 0 » / préfixe 0.0.0.0/0 :
IP non routée ce jour-là. Seule la source CAIDA est lue : ripe_rrc00 mélange des préfixes moins
spécifiques (8.8.8.8 alternait AS15169 et AS3356 8.0.0.0/12, observé le 2026-12-09).
Le service ne garde qu'environ 100 jours (meta.expected_interval) : pour un historique long, voir ripestat.
Un changement d'ASN récent signale un changement d'hébergeur ou de fournisseur.
Testé le 2026-12-09 : 1.1.1.1 (100 relevés, AS13335 1.1.1.0/24), 2606:4700:4700::1111 (v6), 10.1.2.3 (ASN 0).
"""
from __future__ import annotations

import ipaddress
from datetime import date, timedelta

import httpx

from app.core import store
from app.core.http import PANDITE_UA
from app.core.models import InputType, Query, Result
from app.core.registry import module

API = "https://ipasnhistory.circl.lu/ip"
HEADERS = {"Accept": "application/json", "User-Agent": PANDITE_UA}
WINDOW_DAYS = 100
TTL = 24 * 3600


def periods(response: dict) -> list[dict]:
    """Relevés consécutifs identiques regroupés : [{asn, prefix, first, last, days}], du plus récent au plus ancien."""
    rows = sorted((k[:10], v.get("asn"), v.get("prefix")) for k, v in response.items()
                  if isinstance(v, dict) and v.get("source", "caida") == "caida")
    out: list[dict] = []
    for day, asn, prefix in rows:
        if out and out[-1]["asn"] == asn and out[-1]["prefix"] == prefix:
            out[-1]["last"] = day
            out[-1]["days"] += 1
        else:
            out.append({"asn": asn, "prefix": prefix, "first": day, "last": day, "days": 1})
    return out[::-1]


def label(p: dict) -> str:
    who = "non routée" if str(p["asn"]) == "0" else f"AS{p['asn']} · {p['prefix']}"
    return f"{who} · {p['first']} → {p['last']} ({p['days']} relevés)"


@module(name="ipasn_history", inputs={InputType.IP}, timeout=30,
        description="ASN de l'IP jour par jour sur ~100 jours (CIRCL IP ASN History) : changements d'hébergeur")
async def run(query: Query, client: httpx.AsyncClient) -> list[Result]:
    ip = ipaddress.ip_address(query.value)
    base = dict(module="ipasn_history", platform=f"Historique ASN {ip}", domain="circl.lu", category="info")
    if not ip.is_global:
        return [Result(**base, exists=None, error="adresse privée ou réservée : pas de routage public")]
    first = (date.today() - timedelta(days=WINDOW_DAYS)).isoformat()
    payload = {"ip": str(ip), "source": "caida", "address_family": f"v{ip.version}", "first": first}
    key = f"{ip}:{first}"
    d = await store.cache_get("ipasn_history", key)
    if d is None:
        try:
            r = await client.post(API, json=payload, timeout=25, headers=HEADERS)
        except httpx.HTTPError as e:
            return [Result(**base, exists=None, error=f"CIRCL injoignable ({type(e).__name__})")]
        try:
            d = r.json() if r.status_code == 200 else None
        except ValueError:
            d = None
        if not isinstance(d, dict) or not isinstance(d.get("response"), dict):
            return [Result(**base, exists=None, error=f"CIRCL : HTTP {r.status_code}, réponse inattendue")]
        await store.cache_set("ipasn_history", key, d, TTL)
    ps = periods(d["response"])
    routed = [p for p in ps if str(p["asn"]) != "0"]
    if not ps:
        return [Result(**base, exists=False, data={"ip": str(ip), "note": "aucun relevé sur la période"})]
    data = {"ip": str(ip), "depuis": first, "periodes": [label(p) for p in ps]}
    asns = list(dict.fromkeys(str(p["asn"]) for p in routed))
    if len(asns) > 1:
        data["changement_d_asn"] = " → ".join(f"AS{a}" for a in reversed(asns))
    return [Result(**base, exists=bool(routed), data=data)]

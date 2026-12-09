"""IP -> réseau (ASN) qui l'annonce, décrit par lui-même dans PeeringDB : nom, site, type de réseau
(FAI, hébergeur, contenu, entreprise…), portée, politique d'interconnexion, points d'échange.

Étapes (sans clé, aucune requête vers la cible) :
1. ASN d'origine de l'IP via RIPEstat prefix-overview (même appel et même cache que le module ripestat) ;
2. GET https://www.peeringdb.com/api/net?asn=<ASN> : data[] (vide + 404 « Entity not found » si le réseau
   ne s'est pas inscrit, cas fréquent des petits réseaux : ce n'est pas une erreur).
Utile pour savoir si une IP appartient à un FAI grand public (box d'un particulier), à un hébergeur
ou à une entreprise.
Testé le 2026-12-09 : AS15169 (Google LLC, Content), AS13335 (Cloudflare), AS4294960000 (404).
"""
from __future__ import annotations

import asyncio
import ipaddress

import httpx

from app.core import store
from app.core.http import PANDITE_UA, get_with_retry
from app.core.models import InputType, Query, Result
from app.core.registry import module
from app.modules.ripestat import call as ripestat_call

API = "https://www.peeringdb.com/api/net"
HEADERS = {"Accept": "application/json", "User-Agent": PANDITE_UA}
TTL = 7 * 86400
KEEP = {"name": "nom", "aka": "aussi_appele", "website": "site", "info_type": "type", "info_scope": "portee",
        "info_traffic": "trafic", "policy_general": "politique_peering", "irr_as_set": "as_set",
        "ix_count": "points_d_echange", "fac_count": "centres_de_donnees"}


def parse(net: dict) -> dict:
    data = {label: net[k] for k, label in KEEP.items() if net.get(k) not in (None, "", [])}
    if net.get("info_types"):
        data["type"] = ", ".join(net["info_types"])
    if net.get("created"):
        data["inscrit_le"] = net["created"][:10]
    if net.get("updated"):
        data["mis_a_jour_le"] = net["updated"][:10]
    return data


async def network(client: httpx.AsyncClient, asn: str) -> tuple[dict | None, str | None]:
    """({} si non inscrit, dict du réseau sinon), erreur."""
    cached = await store.cache_get("peeringdb", asn)
    if cached is not None:
        return cached, None
    try:
        r = await get_with_retry(client, API, params={"asn": asn}, timeout=20, headers=HEADERS)
    except httpx.HTTPError as e:
        return None, f"PeeringDB injoignable ({type(e).__name__})"
    if r.status_code == 429:
        return None, "PeeringDB : quota dépassé (HTTP 429)"
    try:
        body = r.json()
    except ValueError:
        return None, f"PeeringDB : HTTP {r.status_code}, réponse non JSON"
    if r.status_code == 404 or (r.status_code == 200 and not body.get("data")):
        net: dict = {}
    elif r.status_code == 200:
        net = body["data"][0]
    else:
        return None, f"PeeringDB : HTTP {r.status_code}"
    await store.cache_set("peeringdb", asn, net, TTL)
    return net, None


@module(name="peeringdb", inputs={InputType.IP}, timeout=40,
        description="Réseau qui annonce l'IP (PeeringDB) : FAI, hébergeur, contenu, entreprise")
async def run(query: Query, client: httpx.AsyncClient) -> list[Result]:
    ip = query.value
    base = dict(module="peeringdb", platform=f"Réseau de {ip}", domain="peeringdb.com", category="info")
    if not ipaddress.ip_address(ip).is_global:
        return [Result(**base, exists=None, error="adresse privée ou réservée")]
    overview, err = await ripestat_call(client, "prefix-overview", ip)
    if overview is None:
        return [Result(**base, exists=None, error=f"ASN introuvable : {err}")]
    asns = [str(a["asn"]) for a in overview.get("asns") or [] if a.get("asn")]
    if not asns:
        return [Result(**base, exists=False, data={"ip": ip, "note": "IP non annoncée : aucun ASN d'origine"})]
    nets = await asyncio.gather(*(network(client, asn) for asn in asns[:2]))
    out = []
    for asn, (net, nerr) in zip(asns, nets):
        b = {**base, "platform": f"Réseau AS{asn}",
             "url": f"https://www.peeringdb.com/asn/{asn}" if net else None}  # fiche absente : 404
        if net is None:
            out.append(Result(**b, exists=None, error=nerr))
        elif not net:
            out.append(Result(**b, exists=False, data={"ip": ip, "asn": f"AS{asn}",
                                                       "note": "réseau non inscrit dans PeeringDB"}))
        else:
            out.append(Result(**b, exists=True, data={"ip": ip, "asn": f"AS{asn}", **parse(net)}))
    return out

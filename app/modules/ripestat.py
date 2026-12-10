"""IP (ou IP d'un domaine) -> préfixe BGP annoncé, ASN et son titulaire, historique des ASN d'origine (RIPEstat).

Source : RIPEstat Data API (stat.ripe.net/data/<appel>/data.json, sans clé, remplace BGPView fermé) :
- prefix-overview : préfixe annoncé contenant l'IP, ASN d'origine et titulaire, bloc IANA / RIR ;
- routing-history : origines BGP successives (par ASN : préfixes et périodes de visibilité) ;
- as-overview : nom du titulaire d'un ASN de l'historique.
L'historique brut contient des annonces parasites (fuites, détournements de quelques jours) : seules les
origines visibles au moins MIN_DAYS jours au total sont gardées (1.1.1.1 : AS13335 depuis 2018,
AS15169 de 2012 à 2016… ; une cinquantaine d'origines brèves sont écartées).
Testé le 2026-12-09 : 8.8.8.8 (8.8.8.0/24, AS15169), 1.1.1.1, 10.1.2.3 (non annoncé, « Private Use »).
"""
from __future__ import annotations

import asyncio
import ipaddress
from datetime import datetime

import dns.asyncresolver
import httpx

from app.core import store
from app.core.http import PANDITE_UA, get_with_retry
from app.core.models import InputType, Query, Result
from app.core.registry import module
from app.modules.ip_info import _resolve as resolve_ips

API = "https://stat.ripe.net/data/{call}/data.json"
HEADERS = {"Accept": "application/json", "User-Agent": PANDITE_UA}
TTL = 24 * 3600
MAX_IPS = 2
MIN_DAYS = 30
MAX_ORIGINS = 6


async def call(client: httpx.AsyncClient, name: str, resource: str) -> tuple[dict | None, str | None]:
    """(data, erreur) d'un appel RIPEstat, en cache 24 h."""
    key = f"{name}:{resource}"
    cached = await store.cache_get("ripestat", key)
    if cached is not None:
        return cached, None
    try:
        r = await get_with_retry(client, API.format(call=name), params={"resource": resource}, timeout=40,
                                 headers=HEADERS)
    except httpx.HTTPError as e:
        return None, f"RIPEstat injoignable ({type(e).__name__})"
    if r.status_code == 429:
        return None, "RIPEstat : quota dépassé (HTTP 429)"
    try:
        body = r.json()
    except ValueError:
        return None, f"RIPEstat : HTTP {r.status_code}, réponse non JSON"
    if r.status_code != 200 or body.get("status") != "ok":
        return None, f"RIPEstat : HTTP {r.status_code} ({body.get('status') or 'erreur'})"
    data = body.get("data") or {}
    await store.cache_set("ripestat", key, data, TTL)
    return data, None


def _ts(value: str) -> datetime:
    return datetime.fromisoformat(value[:19])


def origins(history: dict, min_days: int = MIN_DAYS) -> list[dict]:
    """[{asn, prefixes, first, last, days}] des origines durables, de la plus récente à la plus ancienne."""
    out = []
    for o in history.get("by_origin") or []:
        spans = [(_ts(t["starttime"]), _ts(t["endtime"]))
                 for p in o.get("prefixes") or [] for t in p.get("timelines") or []
                 if t.get("starttime") and t.get("endtime")]
        if not spans:
            continue
        days = sum((end - start).days + 1 for start, end in spans)
        if days < min_days:
            continue
        out.append({"asn": str(o.get("origin")), "prefixes": sorted({p["prefix"] for p in o["prefixes"]}),
                    "first": min(s for s, _ in spans).strftime("%Y-%m-%d"),
                    "last": max(e for _, e in spans).strftime("%Y-%m-%d"), "days": days})
    return sorted(out, key=lambda o: o["last"], reverse=True)


async def _ip(ip: str, client: httpx.AsyncClient, source: str | None) -> Result:
    base = dict(module="ripestat", platform=f"Routage {ip}", domain="ripe.net", category="info",
                url=f"https://stat.ripe.net/{ip}")
    data: dict = {"ip": ip}
    if source:
        data["resolved_from"] = source
    (overview, err), (history, herr) = await asyncio.gather(call(client, "prefix-overview", ip),
                                                            call(client, "routing-history", ip))
    if overview is None:
        return Result(**base, exists=None, data=data, error=err)
    block = overview.get("block") or {}
    if block.get("desc"):
        data["bloc"] = f"{block.get('resource')} · {block['desc']}"
    if not overview.get("announced"):
        data["annonce"] = "non annoncé sur Internet (BGP)"
        return Result(**base, exists=False, data=data)
    data["prefixe"] = overview.get("resource")
    data["asn"] = [f"AS{a['asn']} · {a.get('holder') or '?'}" for a in overview.get("asns") or []]
    current = {str(a["asn"]) for a in overview.get("asns") or []}
    if history is None:
        data["historique_indisponible"] = herr
    else:
        olds = origins(history)[:MAX_ORIGINS]
        holders = await asyncio.gather(*(call(client, "as-overview", f"AS{o['asn']}") for o in olds))
        data["historique_origines"] = [
            f"AS{o['asn']} · {(h or {}).get('holder') or '?'} · {', '.join(o['prefixes'][:3])} · "
            f"{o['first']} → {o['last']}"
            + (" (actuel)" if o["asn"] in current else "")
            for o, (h, _) in zip(olds, holders)]
        if len({o["asn"] for o in olds}) > 1:
            data["changements_d_origine"] = len({o["asn"] for o in olds}) - 1
    return Result(**base, exists=True, data=data)


@module(name="ripestat", inputs={InputType.IP, InputType.DOMAIN}, timeout=60,
        description="Routage BGP : préfixe, ASN et titulaire, historique des ASN d'origine (RIPEstat)")
async def run(query: Query, client: httpx.AsyncClient) -> list[Result]:
    if query.type is InputType.IP:
        if not ipaddress.ip_address(query.value).is_global:
            return [Result(module="ripestat", platform=f"Routage {query.value}", category="info", exists=None,
                           error="adresse privée ou réservée : pas de routage public")]
        return [await _ip(query.value, client, None)]
    resolver = dns.asyncresolver.Resolver()
    resolver.lifetime = 6
    ips = [ip for ip in await resolve_ips(resolver, query.value) if ipaddress.ip_address(ip).is_global][:MAX_IPS]
    if not ips:
        return [Result(module="ripestat", platform=f"Routage {query.value}", category="info", exists=False,
                       data={"domain": query.value}, error="aucune adresse A/AAAA publique")]
    return list(await asyncio.gather(*(_ip(ip, client, query.value) for ip in ips)))

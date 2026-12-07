"""IP : géolocalisation, FAI et ASN (ipwho.is, sans clé) + reverse DNS (PTR).

Pour un domaine, on résout ses IP (A puis AAAA) et on interroge chacune :
ipwho.is n'accepte pas de nom d'hôte.
"""
from __future__ import annotations

import asyncio
import ipaddress

import dns.asyncresolver
import dns.exception
import dns.resolver
import dns.reversename
import httpx

from app.core.models import InputType, Query, Result
from app.core.registry import module

MAX_IPS = 4


async def _resolve(resolver: dns.asyncresolver.Resolver, domain: str) -> list[str]:
    ips: list[str] = []
    for rtype in ("A", "AAAA"):
        try:
            ips += [r.to_text() for r in await resolver.resolve(domain, rtype)]
        except (dns.resolver.NoAnswer, dns.resolver.NoNameservers, dns.resolver.NXDOMAIN, dns.exception.Timeout):
            pass
    return ips


async def _ptr(resolver: dns.asyncresolver.Resolver, ip: str) -> list[str]:
    try:
        answer = await resolver.resolve(dns.reversename.from_address(ip), "PTR")
    except (dns.resolver.NoAnswer, dns.resolver.NoNameservers, dns.resolver.NXDOMAIN, dns.exception.Timeout):
        return []
    return sorted(r.target.to_text(omit_final_dot=True) for r in answer)


def parse(d: dict) -> dict:
    conn = d.get("connection") or {}
    return {
        "type": d.get("type"),
        "country": d.get("country"),
        "country_code": d.get("country_code"),
        "region": d.get("region"),
        "city": d.get("city"),
        "postal": d.get("postal") or None,
        "latitude": d.get("latitude"),
        "longitude": d.get("longitude"),
        "timezone": (d.get("timezone") or {}).get("id"),
        "isp": conn.get("isp"),
        "org": conn.get("org"),
        "asn": f"AS{conn['asn']}" if conn.get("asn") else None,
        "network_domain": conn.get("domain") or None,
    }


async def _one(ip: str, client: httpx.AsyncClient, resolver: dns.asyncresolver.Resolver, source: str | None) -> Result:
    ptr = await _ptr(resolver, ip)
    base = dict(module="ip_info", platform=f"IP {ip}")
    data = {"ip": ip, "ptr": ptr}
    if source:
        data["resolved_from"] = source
    if not ipaddress.ip_address(ip).is_global:
        return Result(**base, exists=None, data=data, error="adresse privée ou réservée : pas de géolocalisation")

    try:  # une IP injoignable ne doit pas faire perdre les autres (gather plus bas)
        r = await client.get(f"https://ipwho.is/{ip}", headers={"User-Agent": "Mozilla/5.0"})
    except httpx.HTTPError as e:
        return Result(**base, exists=None, data=data, error=f"ipwho.is injoignable ({type(e).__name__})")
    try:
        d = r.json()
    except ValueError:
        return Result(**base, exists=None, data=data, error=f"HTTP {r.status_code}, réponse non JSON")
    if not d.get("success"):
        return Result(**base, exists=None, data=data, error=d.get("message") or f"HTTP {r.status_code}")

    info = parse(d)
    lat, lon = info["latitude"], info["longitude"]
    url = (f"https://www.openstreetmap.org/?mlat={lat}&mlon={lon}#map=11/{lat}/{lon}"
           if lat is not None and lon is not None else None)
    # position approximative : celle du FAI / du bloc d'adresses, pas de la personne
    return Result(**base, exists=True, url=url, domain=info["network_domain"], data={**data, **info})


@module(name="ip_info", inputs={InputType.IP, InputType.DOMAIN}, timeout=25,
        description="IP : géolocalisation approximative, FAI, ASN (ipwho.is) + reverse DNS")
async def run(query: Query, client: httpx.AsyncClient) -> list[Result]:
    resolver = dns.asyncresolver.Resolver()
    resolver.lifetime = 6
    if query.type is InputType.IP:
        return [await _one(query.value, client, resolver, None)]

    ips = (await _resolve(resolver, query.value))[:MAX_IPS]
    if not ips:
        return [Result(module="ip_info", platform=f"IP de {query.value}", exists=False,
                       data={"domain": query.value}, error="aucune adresse A/AAAA")]
    return list(await asyncio.gather(*(_one(ip, client, resolver, query.value) for ip in ips)))

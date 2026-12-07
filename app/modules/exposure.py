"""Domaine / IP -> exposition du serveur, de façon PASSIVE (aucun paquet envoyé à la cible) :
ports ouverts, services et technologies, vulnérabilités connues, autres sites hébergés sur la même IP.

Sources (gratuites, sans clé) :
- Netlas (app.netlas.io/api/host/…) : ports, logiciels, domaines sur l'IP, sous-domaines liés, WHOIS ;
- Shodan InternetDB (internetdb.shodan.io) : ports, CPE, CVE, noms d'hôtes. Certains réseaux
  (écoles, antivirus) coupent shodan.io : la source est alors simplement absente.
Ce sont des résultats de scans faits par ces services (date indiquée), pas un scan lancé par l'outil.
"""
from __future__ import annotations

import asyncio
import ipaddress

import dns.asyncresolver
import dns.exception
import dns.resolver
import httpx

from app.core import store
from app.core.http import get_with_retry
from app.core.models import InputType, Query, Result
from app.core.registry import module

NETLAS = "https://app.netlas.io/api/host/{q}/"
INTERNETDB = "https://internetdb.shodan.io/{ip}"
HEADERS = {"Accept": "application/json", "User-Agent": "pandite (recherche personnelle)"}
TTL = 24 * 3600
MAX_IPS = 2
SHARED_HOSTING = 50  # au-delà, l'IP est un CDN / un hébergement mutualisé : la liste ne dit rien du titulaire
MAX_LIST = 30


async def _json(client: httpx.AsyncClient, source: str, url: str) -> dict | None:
    """Réponse JSON en cache 24 h ; {} = rien de connu ; None = source injoignable."""
    cached = await store.cache_get(source, url)
    if cached is not None:
        return cached
    try:
        r = await get_with_retry(client, url, timeout=20, headers=HEADERS)
    except httpx.HTTPError:
        return None
    if r.status_code == 404:
        data: dict = {}
    elif r.status_code != 200:
        return None
    else:
        try:
            data = r.json()
        except ValueError:
            return None
    await store.cache_set(source, url, data, TTL)
    return data


def netlas_ports(d: dict) -> list[str]:
    seen: dict[tuple[int, str], str] = {}
    for p in d.get("ports") or []:
        port, l4 = p.get("port"), p.get("prot4") or "tcp"
        if port is None:
            continue
        raw = p.get("protocol") if p.get("protocol") == "https" else p.get("prot7") or p.get("protocol")
        proto = (raw or "").replace("_tcp", "").replace("_udp", "")
        if not seen.get((int(port), l4)) or proto == "https":  # 443 annoncé « http » et « https » : garder https
            seen[(int(port), l4)] = proto
    return [f"{port}/{l4} {proto}".strip() for (port, l4), proto in sorted(seen.items())]


def netlas_software(d: dict) -> list[str]:
    out: list[str] = []
    for s in d.get("software") or []:
        for t in s.get("tag") or []:
            name = t.get("fullname") or t.get("name")
            version = next((v.get("version") for v in t.values() if isinstance(v, dict) and v.get("version")), None)
            label = f"{name} {version}" if name and version else name
            if label and label not in out:
                out.append(label)
    return out


def netlas_cves(d: dict) -> list[str]:
    out = []
    for c in d.get("cve") or []:
        if isinstance(c, dict) and c.get("name"):
            score = c.get("base_score")
            out.append(f"{c['name']} ({score})" if score else c["name"])
    return out


def netlas_whois(d: dict) -> dict:
    w = d.get("whois") or {}
    reg = w.get("registrant") or {}
    registrar = w.get("registrar") or {}
    keep = {
        "registrar": registrar.get("name") if isinstance(registrar, dict) else registrar,
        "created": (w.get("created_date") or "")[:10] or None,
        "expires": (w.get("expiration_date") or "")[:10] or None,
        "updated": (w.get("updated_date") or "")[:10] or None,
        "registrant_org": reg.get("organization"),
        "registrant_country": reg.get("country"),
        "registrant_email": reg.get("email"),
    }
    return {k: v for k, v in keep.items() if v and "redacted" not in str(v).lower()}


def scan_date(d: dict) -> str | None:
    dates = [s.get("scan_label") for s in d.get("source") or [] if isinstance(s, dict) and s.get("scan_label")]
    return max(dates) if dates else None


def merge_ports(netlas: list[str], shodan: list[int]) -> list[str]:
    """« 443/tcp https » de Netlas + ports nus de Shodan, sans doublon."""
    known = {int(p.split("/")[0]) for p in netlas}
    return netlas + [f"{p}/tcp" for p in sorted(set(shodan)) if p not in known]


async def _resolve(domain: str) -> list[str]:
    resolver = dns.asyncresolver.Resolver()
    resolver.lifetime = 6
    ips: list[str] = []
    for rtype in ("A", "AAAA"):
        try:
            ips += [r.to_text() for r in await resolver.resolve(domain, rtype)]
        except (dns.resolver.NoAnswer, dns.resolver.NoNameservers, dns.resolver.NXDOMAIN, dns.exception.Timeout):
            pass
    return ips


async def _server(ip: str, client: httpx.AsyncClient, source: str | None) -> Result:
    base = dict(module="exposure", platform=f"Serveur {ip}", domain="netlas.io", category="info",
                url=f"https://app.netlas.io/host/{ip}/")
    if not ipaddress.ip_address(ip).is_global:
        return Result(**base, exists=None, error="adresse privée ou réservée : rien d'indexé")
    nl, sh = await asyncio.gather(_json(client, "netlas", NETLAS.format(q=ip)),
                                  _json(client, "internetdb", INTERNETDB.format(ip=ip)))
    if nl is None and sh is None:
        return Result(**base, exists=None, error="Netlas et Shodan injoignables (réseau ou quota)")
    nl, sh = nl or {}, sh or {}
    ports = merge_ports(netlas_ports(nl), sh.get("ports") or [])
    domains = nl.get("domains") or []
    count = nl.get("domains_count") or len(domains)
    data: dict = {"ip": ip, "ports": ports}
    if source:
        data["resolved_from"] = source
    tech = netlas_software(nl) + [c for c in sh.get("cpes") or [] if c not in netlas_software(nl)]
    if tech:
        data["technologies"] = tech[:MAX_LIST]
    vulns = netlas_cves(nl) + [v for v in sh.get("vulns") or []]
    if vulns:
        data["vulnerabilites_connues"] = sorted(set(vulns))[:MAX_LIST]
    if sh.get("tags"):
        data["tags"] = sh["tags"]
    privacy = [k.removeprefix("is_") for k, v in (nl.get("privacy") or {}).items() if v is True]
    if privacy:
        data["anonymisation"] = privacy  # vpn, proxy, tor…
    if count:
        data["sites_sur_cette_ip"] = count
        if count > SHARED_HOSTING:
            data["note"] = (f"{count} domaines sur cette IP : CDN ou hébergement mutualisé, "
                            "ces voisins ne disent rien du titulaire")
        data["exemples_de_voisins"] = sorted(set(domains + (sh.get("hostnames") or [])))[:MAX_LIST]
    elif sh.get("hostnames"):
        data["noms_d_hote"] = sh["hostnames"][:MAX_LIST]
    if scan_date(nl):
        data["scan_netlas"] = scan_date(nl)
    data["sources"] = [s for s, d in (("Netlas", nl), ("Shodan InternetDB", sh)) if d]
    return Result(**base, exists=bool(ports or count or tech), data=data)


@module(name="exposure", inputs={InputType.IP, InputType.DOMAIN}, timeout=45,
        description="Ports ouverts, services, technologies, CVE et autres sites sur la même IP (Netlas, Shodan InternetDB, passif)")
async def run(query: Query, client: httpx.AsyncClient) -> list[Result]:
    if query.type is InputType.IP:
        return [await _server(query.value, client, None)]

    domain = query.value
    ips = (await _resolve(domain))[:MAX_IPS]
    nl, *servers = await asyncio.gather(_json(client, "netlas", NETLAS.format(q=domain)),
                                        *(_server(ip, client, domain) for ip in ips))
    out: list[Result] = []
    if nl:
        data: dict = {"domain": domain, "ports": netlas_ports(nl)}
        if netlas_software(nl):
            data["technologies"] = netlas_software(nl)[:MAX_LIST]
        related = nl.get("related_domains") or []
        if related:
            data["domaines_lies"] = nl.get("related_domains_count") or len(related)
            data["exemples_de_domaines_lies"] = sorted(related)[:MAX_LIST]
        whois = netlas_whois(nl)
        if whois:
            data["whois"] = whois
        if scan_date(nl):
            data["scan_netlas"] = scan_date(nl)
        out.append(Result(module="exposure", platform=f"Exposition {domain}", domain="netlas.io", category="info",
                          url=f"https://app.netlas.io/host/{domain}/", exists=True, data=data))
    elif not servers and nl is None:
        out.append(Result(module="exposure", platform=f"Exposition {domain}", category="info", exists=None,
                          error="Netlas injoignable et aucune adresse A/AAAA"))
    elif not servers:  # nl == {} : Netlas a répondu, rien d'indexé
        out.append(Result(module="exposure", platform=f"Exposition {domain}", category="info", exists=False,
                          data={"domain": domain, "note": "rien d'indexé par Netlas et aucune adresse A/AAAA"}))
    return out + list(servers)

"""IP -> nœud Tor ? (liste des sorties Tor + annuaire Onionoo du projet Tor)

Sources (publiques, sans clé, publiées par le projet Tor) :
- https://check.torproject.org/torbulkexitlist : une IP de sortie par ligne (~1 200, ~19 ko), en cache 1 h ;
- https://onionoo.torproject.org/details?search=<IP> : relais vus ces 7 derniers jours (surnom, empreinte,
  drapeaux Exit / Guard…, première et dernière apparition, AS, contact déclaré par l'opérateur).
  La recherche Onionoo compare le DÉBUT de l'adresse (192.42.116.9 renvoie aussi .94, .95, .98 : observé
  le 2026-12-09) : seuls les relais dont une adresse est exactement l'IP demandée sont gardés.
Une IP de sortie Tor partagée par des milliers d'utilisateurs ne désigne personne.
Testé le 2026-12-09 : 171.25.193.25 (sortie Tor, relais DFRI161), 8.8.8.8 (absente des deux).
"""
from __future__ import annotations

import asyncio
import ipaddress

import httpx

from app.core import store
from app.core.http import PANDITE_UA, get_with_retry
from app.core.models import InputType, Query, Result
from app.core.registry import module

EXIT_LIST = "https://check.torproject.org/torbulkexitlist"
ONIONOO = "https://onionoo.torproject.org/details"
FIELDS = "nickname,fingerprint,or_addresses,exit_addresses,first_seen,last_seen,running,flags,country,as,as_name,contact"
HEADERS = {"User-Agent": PANDITE_UA}
LIST_TTL = 3600
TTL = 6 * 3600
MAX_RELAYS = 10


async def exit_list(client: httpx.AsyncClient) -> tuple[set[str] | None, str | None]:
    cached = await store.cache_get("tor", "exitlist")
    if cached is not None:
        return set(cached), None
    try:
        r = await get_with_retry(client, EXIT_LIST, timeout=20, headers=HEADERS)
    except httpx.HTTPError as e:
        return None, f"liste des sorties Tor injoignable ({type(e).__name__})"
    if r.status_code != 200:
        return None, f"liste des sorties Tor : HTTP {r.status_code}"
    ips = {ln.strip() for ln in r.text.splitlines() if ln.strip() and not ln.startswith("#")}
    if not ips:
        return None, "liste des sorties Tor vide"
    await store.cache_set("tor", "exitlist", sorted(ips), LIST_TTL)
    return ips, None


def _host(addr: str) -> str:
    """« 171.25.193.25:81 » / « [2001:db8::1]:81 » -> adresse seule, normalisée."""
    host = addr.rsplit(":", 1)[0] if addr.count(":") == 1 or addr.startswith("[") else addr
    host = host.strip("[]")
    try:
        return str(ipaddress.ip_address(host))
    except ValueError:
        return host


def matching_relays(d: dict, ip: str) -> list[dict]:
    out = []
    for relay in d.get("relays") or []:
        addrs = {_host(a) for a in (relay.get("or_addresses") or []) + (relay.get("exit_addresses") or [])}
        if ip in addrs:
            out.append(relay)
    return out


def relay_line(relay: dict) -> str:
    flags = ", ".join(relay.get("flags") or [])
    state = "actif" if relay.get("running") else "arrêté"
    return (f"{relay.get('nickname') or '?'} · {state} · {flags or 'sans drapeau'} · vu de "
            f"{(relay.get('first_seen') or '?')[:10]} à {(relay.get('last_seen') or '?')[:10]}")


async def onionoo(client: httpx.AsyncClient, ip: str) -> tuple[dict | None, str | None]:
    cached = await store.cache_get("onionoo", ip)
    if cached is not None:
        return cached, None
    try:
        r = await get_with_retry(client, ONIONOO, params={"search": ip, "limit": 100, "fields": FIELDS},
                                 timeout=20, headers=HEADERS)
        d = r.json() if r.status_code == 200 else None
    except httpx.HTTPError as e:
        return None, f"Onionoo injoignable ({type(e).__name__})"
    except ValueError:
        return None, "Onionoo : réponse non JSON"
    if d is None:
        return None, f"Onionoo : HTTP {r.status_code}"
    await store.cache_set("onionoo", ip, d, TTL)
    return d, None


@module(name="tor_relay", inputs={InputType.IP}, timeout=25,
        description="Nœud Tor ? (liste officielle des sorties Tor, annuaire Onionoo des relais)")
async def run(query: Query, client: httpx.AsyncClient) -> list[Result]:
    ip = str(ipaddress.ip_address(query.value))
    base = dict(module="tor_relay", platform=f"Tor {ip}", domain="torproject.org", category="info",
                url=f"{ONIONOO}?search={ip}")
    if not ipaddress.ip_address(ip).is_global:
        return [Result(**base, exists=None, error="adresse privée ou réservée")]
    (exits, exit_err), (oo, oo_err) = await asyncio.gather(exit_list(client), onionoo(client, ip))
    if exits is None and oo is None:
        return [Result(**base, exists=None, error=f"{exit_err} ; {oo_err}")]
    relays = matching_relays(oo, ip) if oo is not None else []
    data: dict = {"ip": ip}
    if exits is not None:
        data["sortie_tor_actuelle"] = ip in exits
    if relays:
        data["relais"] = [relay_line(r) for r in relays[:MAX_RELAYS]]
        first = relays[0]
        for key, label in (("as", "as"), ("as_name", "as_nom"), ("country", "pays"), ("contact", "contact_operateur")):
            if first.get(key):
                data[label] = first[key]
    errors = [e for e in (exit_err, oo_err) if e]
    if errors:
        data["sources_en_echec"] = errors
    is_tor = bool(relays) or bool(data.get("sortie_tor_actuelle"))
    if is_tor:
        data["note"] = "adresse d'un relais Tor : partagée par de nombreux utilisateurs, elle ne désigne personne"
    return [Result(**base, exists=is_tor, data=data)]

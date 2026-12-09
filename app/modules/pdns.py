"""DNS passif : historique des résolutions d'un domaine (anciennes IP, anciens serveurs) ou, pour une IP,
les noms qui ont pointé vers elle.

Bases de résolutions observées par des tiers (aucune requête vers la cible) :
- Mnemonic (api.mnemonic.no/pdns/v3/<domaine ou IP>, sans clé) : JSON, dates en millisecondes ;
  « firstSeenTimestamp » vaut parfois 0 (drapeau partialResult) : on prend alors createdTimestamp.
Testé le 2026-12-09 : example.com (997 réponses), 8.8.8.8 (1000, plafonné), domaine inventé -> count 0.
"""
from __future__ import annotations

import ipaddress
from datetime import datetime, timezone

import httpx

from app.core import store
from app.core.http import PANDITE_UA, get_with_retry
from app.core.models import InputType, Query, Result
from app.core.registry import module

MNEMONIC = "https://api.mnemonic.no/pdns/v3/{q}"
HEADERS = {"Accept": "application/json", "User-Agent": PANDITE_UA}
LIMIT = 200
MAX_LIST = 60
SHARED_HOSTING = 50  # au-delà, l'IP est un CDN / un hébergement mutualisé
TTL = 24 * 3600


def _day(ts: float | None) -> str | None:
    if not ts or ts <= 0:
        return None
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d")


def norm_value(rrtype: str, value: str) -> str:
    """IP compressée (2a04:4e42:0000::0223 = 2a04:4e42::223), nom sans point final ni majuscules."""
    value = (value or "").strip()
    if rrtype in ("A", "AAAA"):
        try:
            return str(ipaddress.ip_address(value))
        except ValueError:
            return value
    return value.rstrip(".").lower()


def parse_mnemonic(d: dict) -> list[dict]:
    """[{type, name, value, first, last, count, sources}] depuis la réponse Mnemonic."""
    out = []
    for x in d.get("data") or []:
        rrtype = (x.get("rrtype") or "").upper()
        first = x.get("firstSeenTimestamp") or x.get("createdTimestamp")
        last = x.get("lastSeenTimestamp") or x.get("lastUpdatedTimestamp")
        out.append({"type": rrtype, "name": norm_value("CNAME", x.get("query") or ""),
                    "value": norm_value(rrtype, x.get("answer") or ""),
                    "first": _day(first / 1000 if first else None), "last": _day(last / 1000 if last else None),
                    "count": x.get("times") or 0, "sources": ["Mnemonic"]})
    return out


def merge(*lists: list[dict]) -> list[dict]:
    """Fusionne les enregistrements identiques (type, nom, valeur) : dates les plus larges, sources cumulées."""
    by_key: dict[tuple, dict] = {}
    for rows in lists:
        for r in rows:
            key = (r["type"], r["name"], r["value"])
            if key not in by_key:
                by_key[key] = {**r, "sources": list(r["sources"])}
                continue
            m = by_key[key]
            m["first"] = min(filter(None, (m["first"], r["first"])), default=None)
            m["last"] = max(filter(None, (m["last"], r["last"])), default=None)
            m["count"] = (m["count"] or 0) + (r["count"] or 0)
            m["sources"] += [s for s in r["sources"] if s not in m["sources"]]
    return sorted(by_key.values(), key=lambda r: (r["last"] or "", r["first"] or ""), reverse=True)


def line(r: dict, show: str) -> str:
    """« A 104.20.23.154 · 2026-04-10 → 2026-12-09 · Mnemonic + Robtex »."""
    period = f"{r['first'] or '?'} → {r['last'] or '?'}"
    return f"{r['type']} {r[show]} · {period} · {' + '.join(r['sources'])}"


async def fetch_json(client: httpx.AsyncClient, source: str, url: str) -> tuple[dict | None, str | None]:
    """(JSON, erreur) avec cache 24 h."""
    cached = await store.cache_get(source, url)
    if cached is not None:
        return cached, None
    try:
        r = await get_with_retry(client, url, timeout=20, headers=HEADERS)
    except httpx.HTTPError as e:
        return None, f"{source} injoignable ({type(e).__name__})"
    if r.status_code == 429:
        return None, f"{source} : quota dépassé (HTTP 429)"
    if r.status_code != 200:
        return None, f"{source} : HTTP {r.status_code}"
    try:
        data = r.json()
    except ValueError:
        return None, f"{source} : réponse non JSON"
    await store.cache_set(source, url, data, TTL)
    return data, None


async def mnemonic(client: httpx.AsyncClient, q: str) -> tuple[list[dict] | None, int, str | None]:
    """(enregistrements, total annoncé, erreur)."""
    d, err = await fetch_json(client, "mnemonic_pdns", MNEMONIC.format(q=q) + f"?limit={LIMIT}")
    if d is None:
        return None, 0, err
    return parse_mnemonic(d), int(d.get("count") or 0), None


def build(query: Query, rows: list[dict], totals: dict[str, int], errors: list[str]) -> Result:
    q = query.value
    is_ip = query.type is InputType.IP
    base = dict(module="pdns", platform=f"DNS passif {q}", domain="mnemonic.no", category="info",
                url=MNEMONIC.format(q=q))  # l'interface web (SPA) n'a pas d'adresse de recherche directe
    data: dict = {"cible": q, "sources": [s for s, n in totals.items() if n is not None]}
    if errors:
        data["sources_en_echec"] = errors
    if is_ip:
        rows = [r for r in rows if r["value"] == q]
        names = sorted({r["name"] for r in rows})
        total = max([n for n in totals.values() if n] + [len(names)])
        data["noms_ayant_pointe_ici"] = total
        data["exemples"] = [line(r, "name") for r in rows[:MAX_LIST]]
        if total > SHARED_HOSTING:
            data["note"] = (f"{total} noms vus sur cette IP : CDN ou hébergement mutualisé, "
                            "ces voisins ne disent rien du titulaire")
    else:
        rows = [r for r in rows if r["name"] == q]
        data["enregistrements"] = [line(r, "value") for r in rows[:MAX_LIST]]
        data["ip_passees"] = sorted({r["value"] for r in rows if r["type"] in ("A", "AAAA")})[:MAX_LIST]
        both = [r for r in rows if len(r["sources"]) > 1]
        if len(data["sources"]) > 1:
            data["vus_par_plusieurs_sources"] = len(both)
    return Result(**base, exists=bool(rows), data=data)


@module(name="pdns", inputs={InputType.DOMAIN, InputType.IP}, timeout=30,
        description="DNS passif : anciennes résolutions du domaine, ou noms ayant pointé vers l'IP (Mnemonic)")
async def run(query: Query, client: httpx.AsyncClient) -> list[Result]:
    q = query.value
    if query.type is InputType.IP and not ipaddress.ip_address(q).is_global:
        return [Result(module="pdns", platform=f"DNS passif {q}", category="info", exists=None,
                       error="adresse privée ou réservée : rien d'observé")]
    rows, total, err = await mnemonic(client, q)
    if rows is None:
        return [Result(module="pdns", platform=f"DNS passif {q}", category="info", exists=None, error=err)]
    return [build(query, merge(rows), {"Mnemonic": total}, [])]

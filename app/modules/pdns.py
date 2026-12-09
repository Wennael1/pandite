"""DNS passif : historique des résolutions d'un domaine (anciennes IP, anciens serveurs) ou, pour une IP,
les noms qui ont pointé vers elle.

Bases de résolutions observées par des tiers (aucune requête vers la cible) :
- Mnemonic (api.mnemonic.no/pdns/v3/<domaine ou IP>, sans clé) : JSON, dates en millisecondes ;
  « firstSeenTimestamp » vaut parfois 0 (drapeau partialResult) : on prend alors createdTimestamp.
  Débit limité par crédit : au-delà, HTTP 402 « resource.limit.exceeded » avec
  metaData.millisUntilResourcesAvailable (quelques secondes, observé) : on attend une fois si c'est court.
- Robtex (freeapi.robtex.com/pdns/forward/<domaine>, /pdns/reverse/<IP>, sans clé) : une ligne JSON par
  enregistrement (rrname, rrdata, rrtype, time_first, time_last en secondes, count), « [] » si rien.
Les deux sont interrogées en parallèle ; un enregistrement vu par les deux est marqué « Mnemonic + Robtex »
(recoupement). Une source en panne n'efface pas l'autre.
Testé le 2026-12-09 : example.com (997 réponses Mnemonic ; NS, A, AAAA chez Robtex), 8.8.8.8 (1000, plafonné),
1.1.1.1 (reverse Robtex), domaine inventé -> count 0 / « [] ».
"""
from __future__ import annotations

import asyncio
import ipaddress
import json
from datetime import datetime, timezone

import httpx

from app.core import store
from app.core.http import PANDITE_UA, get_with_retry
from app.core.models import InputType, Query, Result
from app.core.registry import module

MNEMONIC = "https://api.mnemonic.no/pdns/v3/{q}"
ROBTEX = "https://freeapi.robtex.com/pdns/{way}/{q}"
HEADERS = {"Accept": "application/json", "User-Agent": PANDITE_UA}
LIMIT = 100  # chaque réponse consomme un crédit proportionnel à sa taille (402 au-delà)
MAX_WAIT = 8.0  # attente maximale acceptée sur un 402 Mnemonic (millisUntilResourcesAvailable)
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
    return value.rstrip(".").lower() or "."  # « . » seul : MX nul (le domaine refuse le courrier)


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


async def fetch_json(client: httpx.AsyncClient, source: str, label: str, url: str,
                     ndjson: bool = False) -> tuple[dict | None, str | None]:
    """(JSON, erreur) avec cache 24 h."""
    cached = await store.cache_get(source, url)
    if cached is not None:
        return cached, None
    for attempt in range(2):
        try:
            r = await get_with_retry(client, url, timeout=20, headers=HEADERS)
        except httpx.HTTPError as e:
            return None, f"{label} injoignable ({type(e).__name__})"
        wait = mnemonic_wait(r) if r.status_code == 402 else None
        if wait is None or wait > MAX_WAIT or attempt:
            break
        await asyncio.sleep(wait)  # Mnemonic : crédit de ressources épuisé pour quelques secondes
    if r.status_code in (402, 429):
        return None, f"{label} : quota dépassé (HTTP {r.status_code})"
    if r.status_code != 200:
        return None, f"{label} : HTTP {r.status_code}"
    try:
        data = parse_ndjson(r.text) if ndjson else r.json()
    except ValueError:
        return None, f"{label} : réponse non JSON"
    await store.cache_set(source, url, data, TTL)
    return data, None


def mnemonic_wait(r: httpx.Response) -> float | None:
    """Secondes à attendre d'après une réponse 402 « resource.limit.exceeded » de Mnemonic."""
    try:
        ms = (r.json().get("metaData") or {}).get("millisUntilResourcesAvailable")
    except (ValueError, AttributeError):
        return None
    return ms / 1000 if isinstance(ms, (int, float)) and ms >= 0 else None


def parse_ndjson(text: str) -> dict:
    """Robtex : une ligne JSON par enregistrement, ou « [] » si rien n'est connu."""
    rows = [json.loads(ln) for ln in text.splitlines() if ln.strip()]
    return {"data": [x for x in rows if isinstance(x, dict)]}


def parse_robtex(d: dict) -> list[dict]:
    out = []
    for x in d.get("data") or []:
        rrtype = (x.get("rrtype") or "").upper()
        out.append({"type": rrtype, "name": norm_value("CNAME", x.get("rrname") or ""),
                    "value": norm_value(rrtype, x.get("rrdata") or ""),
                    "first": _day(x.get("time_first")), "last": _day(x.get("time_last")),
                    "count": x.get("count") or 0, "sources": ["Robtex"]})
    return out


async def robtex(client: httpx.AsyncClient, q: str, is_ip: bool) -> tuple[list[dict] | None, int, str | None]:
    url = ROBTEX.format(way="reverse" if is_ip else "forward", q=q)
    d, err = await fetch_json(client, "robtex_pdns", "Robtex", url, ndjson=True)
    if d is None:
        return None, 0, err
    rows = parse_robtex(d)
    return rows, len(rows), None


async def mnemonic(client: httpx.AsyncClient, q: str) -> tuple[list[dict] | None, int, str | None]:
    """(enregistrements, total annoncé, erreur)."""
    d, err = await fetch_json(client, "mnemonic_pdns", "Mnemonic", MNEMONIC.format(q=q) + f"?limit={LIMIT}")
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
        description="DNS passif : anciennes résolutions du domaine, ou noms ayant pointé vers l'IP (Mnemonic, Robtex)")
async def run(query: Query, client: httpx.AsyncClient) -> list[Result]:
    q = query.value
    is_ip = query.type is InputType.IP
    if is_ip and not ipaddress.ip_address(q).is_global:
        return [Result(module="pdns", platform=f"DNS passif {q}", category="info", exists=None,
                       error="adresse privée ou réservée : rien d'observé")]
    (mn, mn_total, mn_err), (rb, rb_total, rb_err) = await asyncio.gather(mnemonic(client, q), robtex(client, q, is_ip))
    if mn is None and rb is None:
        return [Result(module="pdns", platform=f"DNS passif {q}", category="info", exists=None,
                       error=f"{mn_err} ; {rb_err}")]
    totals = {name: total for name, rows, total in (("Mnemonic", mn, mn_total), ("Robtex", rb, rb_total))
              if rows is not None}
    return [build(query, merge(mn or [], rb or []), totals, [e for e in (mn_err, rb_err) if e])]

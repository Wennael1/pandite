"""Domaine -> pages du domaine archivées par Common Crawl lors de la dernière collecte (index CDX).

Aucune requête vers le site : on lit l'index public de Common Crawl.
- https://index.commoncrawl.org/collinfo.json : liste des collectes, la plus récente en premier
  (« CC-MAIN-2026-47 », du 2026-11-06 au 2026-11-19), en cache 7 jours ;
- <cdx-api>?url=<domaine>&matchType=domain&output=json&limit=N&fl=url,timestamp,status,mime :
  une ligne JSON par capture (sous-domaines inclus) ; domaine inconnu -> HTTP 404
  {"message": "No Captures found for: …"}.
Le serveur d'index est lent et instable (6-10 s, 502 / 504 fréquents, observé le 2026-12-09) : une relance,
puis « inconnu ». Complète la Wayback Machine : d'autres pages, d'autres sous-domaines, d'autres dates.
"""
from __future__ import annotations

import json
from urllib.parse import urlsplit

import httpx

from app.core import store
from app.core.domains import is_webmail
from app.core.http import PANDITE_UA, get_with_retry
from app.core.models import InputType, Query, Result
from app.core.registry import module

COLLINFO = "https://index.commoncrawl.org/collinfo.json"
HEADERS = {"User-Agent": PANDITE_UA}
LIMIT = 300
MAX_LIST = 40
TTL = 24 * 3600
COLL_TTL = 7 * 86400


async def latest_index(client: httpx.AsyncClient) -> tuple[dict | None, str | None]:
    cached = await store.cache_get("commoncrawl", "collinfo")
    if cached is not None:
        return cached, None
    try:
        r = await get_with_retry(client, COLLINFO, timeout=20, headers=HEADERS)
        colls = r.json() if r.status_code == 200 else None
    except httpx.HTTPError as e:
        return None, f"Common Crawl injoignable ({type(e).__name__})"
    except ValueError:
        colls = None
    if not colls or not isinstance(colls, list) or not colls[0].get("cdx-api"):
        return None, "Common Crawl : liste des collectes illisible"
    await store.cache_set("commoncrawl", "collinfo", colls[0], COLL_TTL)
    return colls[0], None


def parse_lines(text: str) -> list[dict]:
    out = []
    for ln in text.splitlines():
        try:
            x = json.loads(ln)
        except ValueError:
            continue
        if isinstance(x, dict) and x.get("url"):
            out.append(x)
    return out


def summarize(rows: list[dict], domain: str) -> dict:
    urls = list(dict.fromkeys(r["url"] for r in rows))
    hosts = sorted({(urlsplit(u).hostname or "").lower() for u in urls} - {""})
    # pages réussies, sans paramètres (« /?ref=site-x » répété des dizaines de fois sinon)
    pages = list(dict.fromkeys(r["url"].split("?", 1)[0] for r in rows if r.get("status") == "200"))
    stamps = sorted(r.get("timestamp", "") for r in rows if r.get("timestamp"))
    data = {"captures": len(rows), "urls_distinctes": len(urls),
            "hotes": [h for h in hosts if h == domain or h.endswith("." + domain)][:MAX_LIST],
            "exemples": (pages or urls)[:MAX_LIST],
            # le serveur ne renvoie que la 1re page de l'index (python.org : 253 captures sur 12 pages)
            "note": "échantillon : première page de l'index, dans son ordre (hôte racine d'abord)"}
    if stamps:
        data["periode"] = f"{_day(stamps[0])} → {_day(stamps[-1])}"
    return data


def _day(stamp: str) -> str:
    return f"{stamp[:4]}-{stamp[4:6]}-{stamp[6:8]}"


@module(name="commoncrawl", inputs={InputType.DOMAIN, InputType.EMAIL}, timeout=60,
        description="Pages du domaine archivées par Common Crawl (dernière collecte)")
async def run(query: Query, client: httpx.AsyncClient) -> list[Result]:
    domain = query.domain
    if query.type is InputType.EMAIL and is_webmail(domain):
        return []  # Gmail, Outlook… : décrit le fournisseur, pas la personne
    base = dict(module="commoncrawl", platform=f"Common Crawl {domain}", domain="commoncrawl.org", category="info")
    coll, err = await latest_index(client)
    if coll is None:
        return [Result(**base, exists=None, error=err)]
    params = {"url": domain, "matchType": "domain", "output": "json", "limit": LIMIT, "fl": "url,timestamp,status,mime"}
    url = f"{coll['cdx-api']}?{httpx.QueryParams(params)}"
    base["url"] = url
    key = f"{coll['id']}:{domain}"
    cached = await store.cache_get("commoncrawl", key)
    if cached is None:
        try:
            r = await get_with_retry(client, coll["cdx-api"], params=params, timeout=45, headers=HEADERS)
        except httpx.HTTPError as e:
            return [Result(**base, exists=None, error=f"index Common Crawl injoignable ({type(e).__name__})")]
        if r.status_code == 404 and "No Captures found" in r.text:
            cached = []
        elif r.status_code != 200:
            return [Result(**base, exists=None, error=f"index Common Crawl : HTTP {r.status_code}")]
        else:
            cached = parse_lines(r.text)
        await store.cache_set("commoncrawl", key, cached, TTL)
    data = {"domain": domain, "collecte": f"{coll.get('name') or coll['id']} ({coll.get('from', '')[:10]} → {coll.get('to', '')[:10]})"}
    if not cached:
        return [Result(**base, exists=False, data={**data, "note": "aucune page dans la dernière collecte"})]
    return [Result(**base, exists=True, data={**data, **summarize(cached, domain)})]

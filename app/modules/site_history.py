"""Domaine -> sites actuels et passés.

- passé : une capture Wayback par an, titre de la page lu dans chaque capture échantillonnée ; les années
  consécutives au même titre sont regroupées en périodes (« 2009 → 2016 : Boulangerie Dupont »).
  Un changement complet de titre signale souvent un nouveau propriétaire du domaine ;
- actuel : sous-domaines qui résolvent aujourd'hui, avec leur IP (HackerTarget hostsearch, gratuit,
  ~50 requêtes / jour sans clé).
"""
from __future__ import annotations

import asyncio
import html as htmllib
import re

import httpx

from app.core import store, wayback
from app.core.http import get_with_retry
from app.core.models import InputType, Query, Result
from app.core.registry import module

HOSTSEARCH = "https://api.hackertarget.com/hostsearch/"
TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.S | re.I)
MAX_SAMPLES = 8
MAX_SUBDOMAINS = 100
TTL = 24 * 3600


def sample(rows: list[tuple[str, str]], n: int = MAX_SAMPLES) -> list[tuple[str, str]]:
    """n captures réparties sur toute la période, la première et la dernière toujours incluses."""
    if len(rows) <= n:
        return rows
    idx = sorted({round(i * (len(rows) - 1) / (n - 1)) for i in range(n)})
    return [rows[i] for i in idx]


def page_title(page: str | None, limit: int = 120) -> str | None:
    m = TITLE_RE.search(page or "")
    if not m:
        return None
    title = " ".join(htmllib.unescape(m.group(1)).split())
    return title[:limit] or None


def periods(titled: list[tuple[str, str | None]]) -> list[str]:
    """[(année, titre)] triés -> « 2009 → 2016 : titre » en regroupant les titres identiques consécutifs."""
    out: list[list] = []
    for year, title in titled:
        label = title or "(sans titre)"
        if out and out[-1][2].lower() == label.lower():
            out[-1][1] = year
        else:
            out.append([year, year, label])
    return [f"{a} : {t}" if a == b else f"{a} → {b} : {t}" for a, b, t in out]


HOST_IP_SEP = " → "  # « hôte → ip » : format affiché et mis en cache, relu par subdomains


def parse_hostsearch(text: str, domain: str) -> list[str] | None:
    """« sous.domaine,ip » par ligne ; None si quota ou erreur de l'API."""
    if not text.strip() or "API count exceeded" in text or text.startswith("error"):
        return None
    out = []
    for line in text.splitlines():
        host, _, ip = line.partition(",")
        host = host.strip().lower()
        if host == domain or host.endswith("." + domain):
            out.append(f"{host}{HOST_IP_SEP}{ip.strip()}" if ip.strip() else host)
    return out


async def yearly(client: httpx.AsyncClient, domain: str) -> list[tuple[str, str]] | None:
    """[(horodatage, url)] : une capture 200 par an. None si la Wayback ne répond pas."""
    key = f"yearly:{domain}"
    cached = await store.cache_get("wayback", key)
    if cached is not None:
        return [tuple(x) for x in cached]
    params = {"url": domain, "fl": "timestamp,original", "collapse": "timestamp:4",
              "filter": "statuscode:200", "output": "json"}
    try:
        r = await get_with_retry(client, wayback.CDX, timeout=30, params=params, headers=wayback.HEADERS)
        rows = [tuple(x) for x in (r.json()[1:] if r.text.strip() else [])] if r.status_code == 200 else None
    except (httpx.HTTPError, ValueError):
        rows = None
    if rows is not None:
        await store.cache_set("wayback", key, rows, 7 * 24 * 3600)
    return rows


async def subdomains(client: httpx.AsyncClient, domain: str) -> list[str] | None:
    cached = await store.cache_get("hostsearch", domain)
    if cached is not None:
        return cached
    try:
        r = await get_with_retry(client, HOSTSEARCH, timeout=20, params={"q": domain})
    except httpx.HTTPError:
        return None
    subs = parse_hostsearch(r.text, domain) if r.status_code == 200 else None
    if subs is not None:
        await store.cache_set("hostsearch", domain, subs, TTL)
    return subs


CHARSET_RE = re.compile(rb"""<meta[^>]+charset=["']?([a-zA-Z0-9_-]+)""", re.I)


def decode(raw: bytes) -> str:
    """Les pages anciennes sont souvent en ISO-8859-1 déclaré seulement dans une balise meta."""
    m = CHARSET_RE.search(raw[:4096])
    for enc in ([m.group(1).decode()] if m else []) + ["utf-8"]:
        try:
            return raw.decode(enc)
        except (LookupError, UnicodeDecodeError):
            continue
    return raw.decode("cp1252", errors="replace")


async def _title(client: httpx.AsyncClient, ts: str, orig: str) -> str | None | bool:
    """Titre de la capture ; False si la capture n'a pas pu être lue (25 s au plus chacune)."""
    key = f"title:{ts}:{orig}"
    cached = await store.cache_get("wayback", key)
    if cached is not None:
        return cached or None
    try:
        r = await client.get(wayback.snapshot_url(ts, orig, raw=True), headers=wayback.HEADERS, timeout=25)
    except httpx.HTTPError:
        return False
    if r.status_code != 200:
        return False
    title = page_title(decode(r.content[:200_000]))
    await store.cache_set("wayback", key, title or "", 30 * 24 * 3600)
    return title


def words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]{3,}", text.lower())}


def foreign_periods(titled: list[tuple[str, str | None]], domain: str) -> list[str]:
    """Années dont le titre n'a AUCUN mot commun avec le nom du domaine ni avec le titre actuel :
    indice d'un autre site / d'un ancien propriétaire (pas une preuve)."""
    label = domain.split(".")[0]
    current = next((t for _, t in reversed(titled) if t), "") or ""
    ref = words(current) | words(label)
    return [y for y, t in titled if t and label not in t.lower().replace(" ", "") and not words(t) & ref]


@module(name="site_history", inputs={InputType.DOMAIN}, timeout=60,
        description="Sites passés (titres archivés année par année, Wayback) et sous-domaines actifs (HackerTarget)")
async def run(query: Query, client: httpx.AsyncClient) -> list[Result]:
    domain = query.value
    rows, subs = await asyncio.gather(yearly(client, domain), subdomains(client, domain))
    out: list[Result] = []

    base = dict(module="site_history", platform=f"Historique du site {domain}", domain="web.archive.org",
                category="info", url=f"https://web.archive.org/web/*/{domain}")
    if rows is None:
        out.append(Result(**base, exists=None, error="Wayback Machine injoignable (timeout)"))
    elif not rows:
        out.append(Result(**base, exists=False, data={"domain": domain, "note": "aucune capture archivée"}))
    else:
        picked = sample(rows)
        titles = await asyncio.gather(*(_title(client, ts, orig) for ts, orig in picked))
        titled = [(ts[:4], t) for (ts, _), t in zip(picked, titles) if t is not False]
        data = {
            "domain": domain,
            "premiere_capture": f"{rows[0][0][:4]}-{rows[0][0][4:6]}-{rows[0][0][6:8]}",
            "derniere_capture": f"{rows[-1][0][:4]}-{rows[-1][0][4:6]}-{rows[-1][0][6:8]}",
            "annees_archivees": len(rows),
            "periodes": periods(titled),
            "captures": [wayback.snapshot_url(ts, orig) for ts, orig in picked],
        }
        foreign = foreign_periods(titled, domain)
        if foreign:
            data["note"] = (f"site sans rapport avec l'actuel en {', '.join(foreign)} : "
                            "le domaine a peut-être eu un autre propriétaire (à vérifier dans les captures)")
        out.append(Result(**base, exists=True, data=data))

    sub_base = dict(module="site_history", platform=f"Sous-domaines actifs {domain}", domain="hackertarget.com",
                    category="info", url="https://hackertarget.com/find-dns-host-records/")
    if subs is None:
        out.append(Result(**sub_base, exists=None, error="HackerTarget : quota du jour atteint ou injoignable"))
    else:
        out.append(Result(**sub_base, exists=bool(subs),
                          data={"domain": domain, "count": len(subs), "subdomains": subs[:MAX_SUBDOMAINS]}))
    return out

"""Client Wayback Machine partagé : recherche CDX par préfixe et lecture brute d'une capture.

Lent (souvent 10-40 s) : sémaphore global, une relance, cache SQLite 7 jours. Un délai dépassé
donne « inconnu » (None), jamais « absent ». Seules les captures HTTP 200 sont gardées.
"""
from __future__ import annotations

import asyncio

import httpx

from app.core import store
from app.core.http import PANDITE_UA

CDX = "https://web.archive.org/cdx/search/cdx"
HEADERS = {"User-Agent": PANDITE_UA}
_SEM = asyncio.Semaphore(4)
TTL = 7 * 24 * 3600


async def cdx(client: httpx.AsyncClient, url_prefix: str, limit: int = 20) -> list[tuple[str, str]] | None:
    """[(horodatage, url d'origine)] des captures 200 dont l'URL commence par url_prefix ; None si injoignable."""
    key = f"cdx:{url_prefix}:{limit}"
    cached = await store.cache_get("wayback", key)
    if cached is not None:
        return [tuple(x) for x in cached]
    # « url* » sans filtre ni collapse : ~1 s, contre ~18 s avec matchType=prefix+filter+collapse (mesuré)
    params = {"url": url_prefix + "*", "output": "json", "limit": limit * 3, "fl": "timestamp,original,statuscode"}
    rows = None
    async with _SEM:
        for _attempt in range(2):
            try:
                r = await client.get(CDX, params=params, headers=HEADERS, timeout=30)
                if r.status_code == 200:
                    rows = r.json()[1:] if r.text.strip() else []
                    break
            except (httpx.HTTPError, ValueError):
                continue
    if rows is None:
        return None
    seen, out = set(), []
    for ts, orig, status in rows:
        if status == "200" and orig not in seen:  # seules les captures réussies, une par URL
            seen.add(orig)
            out.append((ts, orig))
    out = out[:limit]
    await store.cache_set("wayback", key, out, TTL)
    return out


def snapshot_url(ts: str, original: str, raw: bool = False) -> str:
    return f"https://web.archive.org/web/{ts}{'id_' if raw else ''}/{original}"


async def snapshot(client: httpx.AsyncClient, ts: str, original: str) -> str | None:
    """HTML brut de la capture (sans la barre Wayback) ; None si injoignable."""
    key = f"snap:{ts}:{original}"
    cached = await store.cache_get("wayback", key)
    if cached is not None:
        return cached
    async with _SEM:
        try:
            r = await client.get(snapshot_url(ts, original, raw=True), headers=HEADERS, timeout=40)
        except httpx.HTTPError:
            return None
    if r.status_code != 200:
        return None
    text = r.text[:2_000_000]
    await store.cache_set("wayback", key, text, TTL)
    return text

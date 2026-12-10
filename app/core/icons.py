"""Logos des plateformes : favicon récupéré côté serveur depuis le site lui-même, cache disque.

Aucun service tiers (Google/DuckDuckGo favicons) : la liste des comptes trouvés ne sort pas.
Protection SSRF : domaine public uniquement, chaque redirection est revérifiée.
"""
from __future__ import annotations

import asyncio
import re
import shutil
import time
from html.parser import HTMLParser
from urllib.parse import urljoin
from weakref import WeakValueDictionary

import httpx

from app.core.config import DATA_DIR, HISTORY_DAYS
from app.core.public_http import PublicURLRejected, public_stream
from app.core.sessions import current_session
from app.core import sessions

ICON_DIR = DATA_DIR / "icons"
DOMAIN_RE = re.compile(r"^(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")
MAX_BYTES = 300_000
NEGATIVE_TTL = 7 * 86400  # on réessaie un site sans logo au bout d'une semaine
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"

_locks: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()


def purge_icons(*, legacy: bool = False) -> None:
    now = time.time()
    for folder in (sessions.DATA_DIR / "sessions").glob("*/icons"):
        for path in folder.glob("*"):
            ttl = HISTORY_DAYS * 86400
            if path.suffix == ".none":
                ttl = min(ttl, NEGATIVE_TTL)
            try:
                if path.stat().st_mtime < now - ttl:
                    path.unlink(missing_ok=True)
            except FileNotFoundError:
                pass
    if legacy:
        # L'ancien cache partagé n'est rattaché à aucune session.
        shutil.rmtree(sessions.DATA_DIR / "icons", ignore_errors=True)


def sniff_type(data: bytes) -> str | None:
    """Type d'image d'après les octets (les en-têtes Content-Type des favicons sont souvent faux)."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\x00\x00\x01\x00"):
        return "image/x-icon"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    head = data[:512].lstrip().lower()
    if head.startswith(b"<svg") or (head.startswith(b"<?xml") and b"<svg" in data[:2048].lower()):
        return "image/svg+xml"
    return None


def valid_domain(domain: str) -> bool:
    return bool(DOMAIN_RE.match(domain))


class _IconLinks(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.links: list[tuple[int, int, str]] = []  # (priorité, taille, href)

    def handle_starttag(self, tag, attrs):
        if tag != "link":
            return
        a = {k: v or "" for k, v in attrs}
        rel = a.get("rel", "").lower().split()
        href = a.get("href", "").strip()
        if not href or not ({"icon", "apple-touch-icon", "apple-touch-icon-precomposed"} & set(rel)):
            return
        m = re.match(r"(\d+)x\d+", a.get("sizes", ""))
        size = int(m.group(1)) if m else 0
        prio = 2 if any(r.startswith("apple-touch-icon") for r in rel) else 1
        self.links.append((prio, size, href))


async def _fetch(url: str, limit: int, truncate: bool = False) -> tuple[str, bytes] | None:
    """GET avec redirections vérifiées une à une. Rend (url finale, octets) ou None.
    `truncate` : au-delà de `limit`, garder le début (suffisant pour le <head> d'une page)."""
    for _ in range(5):
        async with public_stream(url, headers={"User-Agent": UA}, timeout=8) as r:
            if r.is_redirect and "location" in r.headers:
                url = urljoin(url, r.headers["location"])
                continue
            if r.status_code != 200:
                return None
            buf = bytearray()
            async for chunk in r.aiter_bytes():
                buf += chunk
                if len(buf) > limit:
                    return (url, bytes(buf[:limit])) if truncate else None
            return url, bytes(buf)
    return None


async def _download(domain: str) -> bytes | None:
    candidates: list[str] = []
    try:
        page = await _fetch(f"https://{domain}/", 300_000, truncate=True)
    except (httpx.HTTPError, PublicURLRejected):
        page = None
    base = f"https://{domain}/"
    if page:
        base = page[0]
        parser = _IconLinks()
        try:
            parser.feed(page[1].decode("utf-8", errors="replace"))
        except Exception:
            pass
        # apple-touch-icon d'abord (souvent 180px), puis les plus grandes icônes
        for _, _, href in sorted(parser.links, key=lambda t: (-t[0], -t[1])):
            if not href.startswith("data:"):
                candidates.append(urljoin(base, href))
    candidates.append(urljoin(base, "/favicon.ico"))
    if base != f"https://{domain}/":
        candidates.append(f"https://{domain}/favicon.ico")

    for url in dict.fromkeys(candidates):  # dédoublonné, ordre conservé
        try:
            got = await _fetch(url, MAX_BYTES)
        except (httpx.HTTPError, PublicURLRejected):
            continue
        if got and sniff_type(got[1]):
            return got[1]
    return None


async def get_icon(domain: str) -> tuple[bytes, str] | None:
    domain = domain.lower().strip(".")
    if domain.startswith("www."):
        domain = domain[4:]
    if not valid_domain(domain):
        return None
    session = current_session()
    folder = session.dir / "icons" if session else ICON_DIR
    folder.mkdir(parents=True, exist_ok=True)
    hit, miss = folder / f"{domain}.bin", folder / f"{domain}.none"

    async with _locks.setdefault(domain, asyncio.Lock()):
        ttl = HISTORY_DAYS * 86400
        if hit.exists() and time.time() - hit.stat().st_mtime < ttl:
            data = hit.read_bytes()
            return data, sniff_type(data) or "application/octet-stream"
        if miss.exists() and time.time() - miss.stat().st_mtime < min(ttl, NEGATIVE_TTL):
            return None
        data = await _download(domain)
        if data is None:
            miss.touch()
            return None
        hit.write_bytes(data)
        miss.unlink(missing_ok=True)
        return data, sniff_type(data)

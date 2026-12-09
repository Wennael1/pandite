"""Domaine -> empreinte du favicon au format Shodan (MurmurHash3 du base64) et lien de recherche Shodan.

Le favicon n'est PAS demandé au site : on lit la dernière copie archivée par la Wayback Machine
(https://web.archive.org/web/<date>id_/https://<domaine>/favicon.ico, octets bruts, redirection vers
la capture la plus proche). Repli sur www.<domaine>.
Empreinte : mmh3.hash(base64.encodebytes(octets)) signée sur 32 bits, comme le filtre Shodan
« http.favicon.hash » ; MurmurHash3 x86_32 réimplémenté ici (vérifié contre la bibliothèque mmh3 :
« foo » -> -156908512, favicon de python.org archivé -> 1195255730, le 2026-12-09).
Seul un LIEN est produit : la recherche Shodan (serveurs qui exposent le même favicon : autres sites du
même propriétaire, panneaux d'administration) se fait dans le navigateur de l'utilisateur, avec son compte.
FOFA (icon_hash) non retenu : fofa.info injoignable depuis le réseau de dev (délai dépassé, 2026-12-09).
"""
from __future__ import annotations

import base64
from datetime import date

import httpx

from app.core import store
from app.core.domains import is_webmail
from app.core.http import PANDITE_UA
from app.core.models import InputType, Query, Result
from app.core.registry import module

WAYBACK = "https://web.archive.org/web/{ts}id_/https://{host}/favicon.ico"
SHODAN = "https://www.shodan.io/search?query=http.favicon.hash%3A{h}"
HEADERS = {"User-Agent": PANDITE_UA}
MAX_ICON = 500_000
TTL = 7 * 86400
IMAGE_MAGIC = (b"\x00\x00\x01\x00", b"\x89PNG", b"GIF8", b"\xff\xd8\xff", b"<svg", b"<?xml", b"RIFF", b"BM")


def murmur3_32(data: bytes, seed: int = 0) -> int:
    """MurmurHash3 x86_32, résultat signé (identique à mmh3.hash)."""
    c1, c2, mask = 0xCC9E2D51, 0x1B873593, 0xFFFFFFFF
    h = seed & mask
    n = len(data) // 4 * 4
    for i in range(0, n, 4):
        k = int.from_bytes(data[i:i + 4], "little")
        k = (k * c1) & mask
        k = ((k << 15) | (k >> 17)) & mask
        k = (k * c2) & mask
        h ^= k
        h = ((h << 13) | (h >> 19)) & mask
        h = (h * 5 + 0xE6546B64) & mask
    tail, k = data[n:], 0
    if len(tail) >= 3:
        k ^= tail[2] << 16
    if len(tail) >= 2:
        k ^= tail[1] << 8
    if tail:
        k ^= tail[0]
        k = (k * c1) & mask
        k = ((k << 15) | (k >> 17)) & mask
        k = (k * c2) & mask
        h ^= k
    h ^= len(data)
    h ^= h >> 16
    h = (h * 0x85EBCA6B) & mask
    h ^= h >> 13
    h = (h * 0xC2B2AE35) & mask
    h ^= h >> 16
    return h - (1 << 32) if h & 0x80000000 else h


def shodan_hash(icon: bytes) -> int:
    return murmur3_32(base64.encodebytes(icon))


def looks_like_icon(body: bytes, content_type: str) -> bool:
    return content_type.startswith("image/") or body.lstrip()[:5].startswith(IMAGE_MAGIC)


async def archived_icon(client: httpx.AsyncClient, host: str) -> tuple[bytes | None, str | None, str | None]:
    """(octets, URL de la capture, erreur) ; (None, None, None) si aucune capture exploitable."""
    url = WAYBACK.format(ts=date.today().strftime("%Y%m%d"), host=host)
    try:
        r = await client.get(url, timeout=40, headers=HEADERS, follow_redirects=True)
    except httpx.HTTPError as e:
        return None, None, f"Wayback injoignable ({type(e).__name__})"
    if r.status_code == 404:
        return None, None, None
    if r.status_code != 200:
        return None, None, f"Wayback : HTTP {r.status_code}"
    body = r.content[:MAX_ICON + 1]
    if not body or len(body) > MAX_ICON or not looks_like_icon(body, r.headers.get("content-type", "")):
        return None, None, None  # page HTML archivée à la place d'une icône : rien d'exploitable
    return body, str(r.url).replace("id_/", "/", 1), None


@module(name="favicon_hash", inputs={InputType.DOMAIN, InputType.EMAIL}, timeout=60,
        description="Empreinte du favicon archivé (format Shodan) et lien de recherche des serveurs qui l'exposent")
async def run(query: Query, client: httpx.AsyncClient) -> list[Result]:
    domain = query.domain
    if query.type is InputType.EMAIL and is_webmail(domain):
        return []  # Gmail, Outlook… : décrit le fournisseur, pas la personne
    base = dict(module="favicon_hash", platform=f"Favicon {domain}", domain="shodan.io", category="info")
    cached = await store.cache_get("favicon_hash", domain)
    if cached is None:
        errors = []
        for host in (domain, f"www.{domain}"):
            icon, capture, err = await archived_icon(client, host)
            if icon:
                cached = {"hash": shodan_hash(icon), "capture": capture, "taille": len(icon)}
                break
            if err:
                errors.append(err)
        else:
            if errors:
                return [Result(**base, exists=None, error=" ; ".join(errors))]
            cached = {}
        await store.cache_set("favicon_hash", domain, cached, TTL)
    if not cached:
        return [Result(**base, exists=False, data={"domain": domain, "note": "aucun favicon archivé par la Wayback Machine"})]
    h = cached["hash"]
    data = {"domain": domain, "empreinte_shodan": h, "filtre": f"http.favicon.hash:{h}",
            "capture": cached["capture"], "taille_octets": cached["taille"],
            "note": "un favicon par défaut (WordPress, nginx…) est partagé par des milliers de sites : sans valeur"}
    return [Result(**base, exists=True, url=SHODAN.format(h=h), data=data)]

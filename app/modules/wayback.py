"""Pseudo -> profils archivés par la Wayback Machine (comptes supprimés, renommés, bloqués en direct).

Pour chaque plateforme, recherche CDX par préfixe puis lecture d'une capture :
- TikTok : la page archivée contient uniqueId. S'il diffère du pseudo cherché, le compte a été RENOMMÉ
  (cas de TP : @oldnick42 -> @newnick42) : pivot fort vers le nouveau pseudo sur tiktok.com ;
- toutes plateformes : emails (« nom[at]gmail.com ») et pseudos « AKA … » de la page -> pivots forts
  (publiés par le titulaire sur son propre profil).
Testé le 2026-11-30 : tiktok.com/@oldnick42 -> uniqueId newnick42 ; reddit.com/user/Xx_EXEMPLE99_xX archivé ;
pseudo inventé -> aucune capture.
"""
from __future__ import annotations

import asyncio
import html as htmllib
import json
import re
from urllib.parse import urlsplit

import httpx

from app.core import wayback
from app.core.models import InputType, Pivot, Query, Result
from app.core.profile_text import extract_aka, extract_emails
from app.core.registry import module

# (plateforme, domaine, préfixe CDX, segment de chemin qui doit être EXACTEMENT le pseudo)
PLATFORMS = [
    ("TikTok", "tiktok.com", "tiktok.com/@{u}", r"^/@([^/?#]+)"),
    ("Reddit", "reddit.com", "reddit.com/user/{u}", r"^/user/([^/?#]+)"),
    ("X", "x.com", "twitter.com/{u}", r"^/([^/?#]+)"),
    ("Instagram", "instagram.com", "instagram.com/{u}", r"^/([^/?#]+)"),
    ("9GAG", "9gag.com", "9gag.com/u/{u}", r"^/u/([^/?#]+)"),
    ("Trello", "trello.com", "trello.com/{u}", r"^/([^/?#]+)"),
]
PROFILE_URL = {"TikTok": "https://www.tiktok.com/@{u}", "Reddit": "https://www.reddit.com/user/{u}/",
               "X": "https://x.com/{u}", "Instagram": "https://www.instagram.com/{u}/",
               "9GAG": "https://9gag.com/u/{u}", "Trello": "https://trello.com/{u}"}
TAG_RE = re.compile(r"<script[^>]*>.*?</script>|<style[^>]*>.*?</style>|<[^>]+>", re.S | re.I)


def own_rows(rows: list[tuple[str, str]], segment_re: str, username: str) -> list[tuple[str, str]]:
    """Le préfixe « @oldnick42 » attrape aussi « @oldnick42zz » : on ne garde que le pseudo exact."""
    keep = []
    for ts, orig in rows:
        m = re.match(segment_re, urlsplit(orig).path)
        if m and m.group(1).lower() == username.lower():
            keep.append((ts, orig))
    return keep


def tiktok_fields(page: str) -> dict:
    def first(key):
        m = re.search(rf'"{key}":"((?:[^"\\]|\\.)*)"', page)
        return json.loads(f'"{m.group(1)}"') if m else None
    return {"uniqueId": first("uniqueId"), "nickname": first("nickname"), "signature": first("signature"),
            "avatar": first("avatarLarger")}


def page_text(page: str) -> str:
    return htmllib.unescape(TAG_RE.sub(" ", page))


async def _one(name, domain, prefix, segment_re, username, client) -> Result | None:
    rows = await wayback.cdx(client, prefix.format(u=username))
    base = dict(module="wayback", platform=f"{name} (archive)", domain=domain,
                url=PROFILE_URL[name].format(u=username))
    if rows is None:
        return Result(**base, exists=None, status_detail="timeout", error="Wayback Machine injoignable ou trop lente")
    rows = own_rows(rows, segment_re, username)
    if not rows:
        return None  # rien d'archivé : pas une preuve d'absence, on ne montre rien
    ts, orig = sorted(rows)[0]
    data = {"username": username, "archived": True, "first_seen": f"{ts[6:8]}/{ts[4:6]}/{ts[:4]}",
            "snapshot_url": wayback.snapshot_url(ts, orig), "captures": len(rows)}
    pivots: list[Pivot] = []
    page = await wayback.snapshot(client, ts, orig)
    if page:
        text = page_text(page)
        if name == "TikTok":
            f = tiktok_fields(page)
            data.update({k: v for k, v in {"nickname": f["nickname"], "bio": f["signature"],
                                           "avatar": f["avatar"]}.items() if v})
            if f["uniqueId"] and f["uniqueId"].lower() != username.lower():
                data["renamed_to"] = f["uniqueId"]
                pivots.append(Pivot(type=InputType.USERNAME, value=f["uniqueId"], domain="tiktok.com",
                                    source=f"Wayback : @{username} renommé en @{f['uniqueId']} sur TikTok"))
            text = " ".join(x for x in (f["signature"], text) if x)
        for email in extract_emails(text)[:3]:
            pivots.append(Pivot(type=InputType.EMAIL, value=email, source=f"Wayback : email publié sur {name} ({username})"))
        for aka in extract_aka(text)[:3]:
            if aka.lower() != username.lower():
                pivots.append(Pivot(type=InputType.USERNAME, value=aka, source=f"Wayback : « AKA » sur {name} ({username})"))
        if pivots:
            data["found_in_archive"] = [p.value for p in pivots]
    return Result(**base, exists=True, evidence_url=data["snapshot_url"], data=data, pivots=pivots)


@module(name="wayback", inputs={InputType.USERNAME}, timeout=90,
        description="Profils archivés (Wayback Machine) : comptes supprimés ou renommés, emails et AKA publiés")
async def run(query: Query, client: httpx.AsyncClient) -> list[Result]:
    found = await asyncio.gather(*(_one(n, d, p, s, query.value, client) for n, d, p, s in PLATFORMS))
    return [r for r in found if r is not None]

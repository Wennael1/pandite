"""Pseudo -> profil public 9GAG (bio, nom, avatar) ; « AKA » et emails de la bio en pivots forts.

9GAG coupe les clients non-navigateur (empreinte TLS) : on imite Chrome avec curl_cffi, UNIQUEMENT pour lire
la page publique d'un profil, jamais pour se connecter (décision du propriétaire du 2026-11-30).
Testé : nickc99 -> 200, bio « AKA Xx_EXEMPLE99_xX » ; pseudo inventé -> 404.
"""
from __future__ import annotations

import json
import re

import httpx
from curl_cffi.requests import AsyncSession

from app.core.models import InputType, Pivot, Query, Result
from app.core.profile_text import extract_aka, extract_emails
from app.core.registry import module

PROFILE_RE = re.compile(r'"profile":(\{"userId".*?\})[,}]')
FIELD_KEYS = ("username", "fullName", "about", "avatarUrl", "creationTs")


def parse_profile(page: str) -> dict | None:
    """Le profil est un objet JSON échappé dans une chaîne JavaScript de la page."""
    text = page.replace('\\"', '"').replace("\\/", "/")
    m = PROFILE_RE.search(text)
    if not m:
        return None
    raw = m.group(1)
    out = {}
    for k in FIELD_KEYS:
        f = re.search(rf'"{k}":("(?:[^"\\]|\\.)*"|\d+|null)', raw)
        if f:
            out[k] = json.loads(f.group(1))
    return out


@module(name="ninegag", inputs={InputType.USERNAME}, timeout=25, description="Profil 9GAG (bio, AKA)")
async def run(query: Query, client: httpx.AsyncClient) -> list[Result]:
    url = f"https://9gag.com/u/{query.value}"
    base = dict(module="ninegag", platform="9GAG", domain="9gag.com", url=url)
    try:
        async with AsyncSession(impersonate="chrome", timeout=15) as s:
            r = await s.get(url)
    except Exception as e:  # erreurs curl : réseau
        return [Result(**base, exists=None, status_detail="network", error=f"{type(e).__name__}: {e}"[:200])]
    if r.status_code == 404:
        return [Result(**base, exists=False)]
    if r.status_code != 200:
        return [Result(**base, exists=None, error=f"HTTP {r.status_code}")]
    prof = parse_profile(r.text)
    if not prof or (prof.get("username") or "").lower() != query.value.lower():
        return [Result(**base, exists=None, error="page de profil 9GAG non reconnue")]
    about = prof.get("about") or ""
    data = {"username": prof.get("username"), "display_name": prof.get("fullName"), "bio": about or None,
            "avatar": None if "default-avatar" in (prof.get("avatarUrl") or "") else prof.get("avatarUrl")}
    pivots = [Pivot(type=InputType.USERNAME, value=a, source=f"9GAG : « AKA » dans la bio de {query.value}")
              for a in extract_aka(about) if a.lower() != query.value.lower()]
    pivots += [Pivot(type=InputType.EMAIL, value=e, source=f"9GAG : email dans la bio de {query.value}")
               for e in extract_emails(about)]
    return [Result(**base, exists=True, data={k: v for k, v in data.items() if v}, pivots=pivots)]

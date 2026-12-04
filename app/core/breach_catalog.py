"""Catalogue public des fuites de Have I Been Pwned (api/v3/breaches), gratuit et sans clé.

Sert uniquement à DÉCRIRE une fuite trouvée ailleurs (XposedOrNot) : est-elle « fabriquée »
(IsFabricated : fausse fuite, adresses inventées) ou une liste de spam (IsSpamList : adresses
collectées pour du démarchage) ? Dans ces deux cas, la présence de l'email ne prouve aucun compte.
Seule la recherche par email de HIBP est payante : elle n'est pas utilisée ici.

Catalogue mis en cache 7 jours (un seul appel par semaine pour tout le serveur). On ne garde que le
nom, le domaine, la date et les indicateurs : aucune classe de données ni description.
Format vérifié le 2026-12-01 : ~1 050 fuites, dont 3 fabriquées et 16 listes de spam.
"""
from __future__ import annotations

import re

import httpx

from app.core import store
from app.core.http import get_with_retry

URL = "https://haveibeenpwned.com/api/v3/breaches"
HEADERS = {"User-Agent": "pandite (recherche personnelle)", "Accept": "application/json"}  # HIBP exige un User-Agent
TTL = 7 * 24 * 3600


def norm(name: str | None) -> str:
    """Nom de fuite comparable entre sources : minuscules, lettres et chiffres seulement."""
    return re.sub(r"[^a-z0-9]", "", (name or "").lower())


def norm_domain(domain: str | None) -> str:
    d = (domain or "").strip().lower().removeprefix("https://").removeprefix("http://").split("/")[0]
    return d.removeprefix("www.")


def compact(raw: list) -> list[dict]:
    """Ne garde que ce qui sert au filtre (pas de classes de données, pas de description)."""
    return [{"name": b.get("Name"), "domain": norm_domain(b.get("Domain")), "date": b.get("BreachDate"),
             "fabricated": bool(b.get("IsFabricated")), "spam": bool(b.get("IsSpamList"))}
            for b in raw if isinstance(b, dict) and b.get("Name")]


async def load(client: httpx.AsyncClient) -> list[dict] | None:
    """Catalogue compacté ; None si HIBP est injoignable (le filtre est alors simplement sauté)."""
    cached = await store.cache_get("breach_catalog", "hibp")
    if cached is not None:
        return cached
    try:
        r = await get_with_retry(client, URL, timeout=20, headers=HEADERS)
        raw = r.json() if r.status_code == 200 else None
    except (httpx.HTTPError, ValueError):
        return None
    if not isinstance(raw, list):
        return None
    out = compact(raw)
    await store.cache_set("breach_catalog", "hibp", out, TTL)
    return out


def lookup(catalog: list[dict] | None, name: str | None, domain: str | None = None) -> dict | None:
    """Entrée du catalogue pour une fuite : par nom normalisé, sinon par domaine.

    Par domaine, on ne conclut « fabriquée / spam » que si TOUTES les fuites connues de ce domaine le sont
    (linkedin.com a à la fois une vraie fuite et un « scrape » marqué spam).
    """
    if not catalog:
        return None
    key = norm(name)
    if key:
        for b in catalog:
            if norm(b["name"]) == key:
                return b
    dom = norm_domain(domain)
    if not dom:
        return None
    same = [b for b in catalog if b["domain"] == dom]
    if same and all(b["fabricated"] or b["spam"] for b in same):
        return {**same[0], "name": same[0]["name"], "by_domain": True}
    return None


def is_noise(entry: dict | None) -> str | None:
    """Raison d'écarter la fuite comme preuve de compte, ou None."""
    if not entry:
        return None
    if entry.get("fabricated"):
        return "fuite fabriquée (HIBP)"
    if entry.get("spam"):
        return "liste de spam (HIBP)"
    return None

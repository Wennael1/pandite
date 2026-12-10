"""Email -> NOMS des fuites de données où il apparaît (API publique XposedOrNot, sans clé).

Source : GET api.xposedornot.com/v1/breach-analytics?email=… (une seule requête par email).
Jamais de mot de passe ni de donnée de la fuite : on garde le nom, le domaine du site, l'année, le
secteur et les CATÉGORIES de données exposées (noms, téléphones…), toute catégorie liée aux mots de
passe (« Passwords », « Password hints », hachages…) et les champs passwords_strength / password_risk
étant écartés.
- un résultat « info » : liste des fuites, data.exposed_categories (union), data.timeline (fuites par
  année), data.sectors (nombre de fuites par secteur) ;
- un compte par fuite liée à un site (l'email avait un compte sur ce site à la date de la fuite), marqué
  data.breach_only : seul, il n'est qu'un indice ; il ne vaut que s'il est corroboré par une autre source
  liée à l'email sur le même site (règle c de investigation.py) ; une disponibilité seule ne suffit pas ;
- les compilations sans site (Collection #1…) et les fuites marquées fabriquées ou listes de spam dans le
  catalogue public HIBP (app/core/breach_catalog.py) ne créent aucun compte : elles restent dans l'info.
Quotas documentés (xposedornot.com/api_doc, vérifiés le 2026-12-01) : 2 req/s, 25 req/h et 100 req/jour
par IP et par endpoint ; partagés entre tous les visiteurs (IP du serveur). Réponse par email en cache 24 h.
Testé le 2026-12-01 : test@example.com -> 216 fuites ; adresse inventée @example.com -> ExposedBreaches null.
"""
from __future__ import annotations

import asyncio
import re
from collections import Counter

import httpx

from app.core.http import PANDITE_UA
from app.core import breach_catalog, store
from app.core.models import InputType, Query, Result
from app.core.registry import module

ANALYTICS = "https://api.xposedornot.com/v1/breach-analytics"
HEADERS = {"Accept": "application/json", "User-Agent": PANDITE_UA}
TTL = 24 * 3600
QUOTAS = (("xposedornot_h", 25, 3600), ("xposedornot_d", 100, 86400))
# catégories de données jamais reprises (mots de passe, indices, hachages, secrets d'authentification)
SECRET_RE = re.compile(r"pass|hash|pin\b|secret|security question|credential|auth token", re.I)
QUOTA_ERROR = "quota XposedOrNot atteint (25 requêtes/heure, 100/jour pour le serveur) : réessayer plus tard"


def _categories(raw: str | None) -> list[str]:
    cats = [c.strip() for c in (raw or "").split(";")]
    return [c for c in cats if c and not SECRET_RE.search(c)]


def _year(raw) -> str:
    m = re.search(r"(19|20)\d\d", str(raw or ""))
    return m.group(0) if m else ""


def parse(payload: dict) -> dict:
    """Réponse brute -> données gardées (aucun champ lié aux mots de passe). breaches == [] si aucune fuite."""
    exposed = payload.get("ExposedBreaches") or {}
    items = exposed.get("breaches_details") if isinstance(exposed, dict) else None
    breaches = []
    for b in items or []:
        if not isinstance(b, dict) or not b.get("breach"):
            continue
        breaches.append({"name": str(b["breach"]), "domain": breach_catalog.norm_domain(b.get("domain")),
                         "year": _year(b.get("xposed_date")), "industry": b.get("industry") or None,
                         "categories": _categories(b.get("xposed_data"))})
    breaches.sort(key=lambda b: (b["year"] or "0000", b["name"].lower()), reverse=True)

    metrics = payload.get("BreachMetrics") or {}
    timeline: dict[str, int] = {}
    yearwise = metrics.get("yearwise_details") if isinstance(metrics, dict) else None
    if isinstance(yearwise, list) and yearwise and isinstance(yearwise[0], dict):
        for k, v in yearwise[0].items():
            y = _year(k)
            if y and isinstance(v, int) and v > 0:
                timeline[y] = v
    if not timeline:  # repli : compté à partir des fuites elles-mêmes
        timeline = dict(Counter(b["year"] for b in breaches if b["year"]))
    categories = sorted({c for b in breaches for c in b["categories"]}, key=str.lower)
    sectors = dict(Counter(b["industry"] for b in breaches if b["industry"]).most_common())
    pastes = payload.get("PastesSummary") or {}
    return {"breaches": breaches, "exposed_categories": categories,
            "timeline": dict(sorted(timeline.items())), "sectors": sectors,
            "pastes": pastes.get("cnt") or 0 if isinstance(pastes, dict) else 0}


async def _take_quotas() -> bool:
    for name, limit, per in QUOTAS:
        if not await store.take_quota(name, limit, per):
            return False
    for _ in range(4):  # rester sous 2 requêtes/s : on attend son tour
        if await store.take_quota("xposedornot", 2, 1):
            return True
        await asyncio.sleep(0.6)
    return False


async def analytics_for(email: str, client: httpx.AsyncClient) -> dict:
    """{"ok": données} ou {"error": message, "detail": cause}. Seules les réponses valides sont mises en cache."""
    key = f"analytics:{email}"
    cached = await store.cache_get("xposedornot", key)
    if cached is not None:
        return {"ok": cached}
    if not await _take_quotas():
        return {"error": QUOTA_ERROR, "detail": "quota"}
    try:
        r = await client.get(ANALYTICS, params={"email": email}, timeout=20, headers=HEADERS)
    except httpx.TimeoutException:
        return {"error": "XposedOrNot : délai dépassé", "detail": "timeout"}
    except httpx.HTTPError as e:
        return {"error": f"XposedOrNot injoignable ({type(e).__name__})", "detail": "network"}
    if r.status_code == 429:
        return {"error": QUOTA_ERROR + " (429)", "detail": "quota"}
    try:
        payload = r.json()
    except ValueError:
        payload = None
    if r.status_code == 404 or (isinstance(payload, dict) and payload.get("Error") == "Not found"):
        data = parse({})
    elif r.status_code == 200 and isinstance(payload, dict):
        data = parse(payload)
    else:
        return {"error": f"XposedOrNot : réponse inattendue (HTTP {r.status_code})", "detail": "error"}
    await store.cache_set("xposedornot", key, data, TTL)
    return {"ok": data}


@module(name="xposedornot", inputs={InputType.EMAIL}, timeout=30,
        description="Noms des fuites de données contenant l'email, catégories exposées et chronologie (XposedOrNot, sans mot de passe)")
async def run(query: Query, client: httpx.AsyncClient) -> list[Result]:
    got = await analytics_for(query.value, client)
    summary = dict(module="xposedornot", platform="Fuites de données (noms)", domain="xposedornot.com",
                   url="https://xposedornot.com/", category="info")
    if "error" in got:
        return [Result(**summary, exists=None, error=got["error"], status_detail=got["detail"])]
    data = got["ok"]
    if not data["breaches"]:
        return [Result(**summary, exists=False)]

    catalog = await breach_catalog.load(client)
    accounts, noise = [], []
    for b in data["breaches"]:
        if not b["domain"]:
            continue  # compilation sans site : aucun compte
        why = breach_catalog.is_noise(breach_catalog.lookup(catalog, b["name"], b["domain"]))
        if why:
            noise.append(f"{b['name']} : {why}")
            continue
        accounts.append(Result(
            module="xposedornot", platform=b["name"], domain=b["domain"], exists=True, url=f"https://{b['domain']}",
            category="account",
            data={"source": "email présent dans une fuite de ce site (indice seul, à corroborer)",
                  "breach_only": True, "breach_year": b["year"], "industry": b["industry"]}))
    info = Result(**summary, exists=True, data={
        "breaches": [f"{b['name']} ({b['year'] or 'date ?'})" for b in data["breaches"]],
        "count": len(data["breaches"]),
        "exposed_categories": data["exposed_categories"],
        "timeline": data["timeline"],
        "sectors": data["sectors"],
        "pastes": data["pastes"],
        "ignored_as_accounts": noise,
        "catalog": "HIBP" if catalog else "indisponible (aucun filtre fabriquée / spam)",
    })
    return [info, *accounts]

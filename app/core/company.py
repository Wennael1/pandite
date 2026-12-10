"""Entrée « Entreprise / SIREN » : outils communs aux modules company_*.

- `fetch_json` : requête JSON (GET ou POST) avec cache 24 h ; une erreur n'est jamais mise en cache.
- `lookup` : fiche de l'API Recherche d'entreprises (la même que app/modules/name_companies.py) pour un SIREN,
  ou candidats pour un nom libre.
- `resolve` : SIREN visé par l'entrée ; un nom libre n'est résolu que s'il désigne UNE seule entreprise au
  nom exact (sinon les modules qui travaillent par identifiant demandent un SIREN, sans deviner).

Tout est en lecture, sans clé ; les résultats sont des renseignements (catégorie « info »), pas un verdict.
"""
from __future__ import annotations

import json
import unicodedata
from dataclasses import dataclass, field

import httpx

from app.core import store
from app.core.http import PANDITE_UA, get_with_retry
from app.core.models import Query, Result

API = "https://recherche-entreprises.api.gouv.fr/search"
ANNUAIRE = "https://annuaire-entreprises.data.gouv.fr/entreprise/"
HEADERS = {"Accept": "application/json", "User-Agent": PANDITE_UA}
TTL = 24 * 3600
CACHE_NS = "company"
MAX_CANDIDATES = 5


async def fetch_json(client: httpx.AsyncClient, url: str, *, params: dict | None = None,
                     body: dict | None = None, timeout: float = 10) -> tuple[dict | list | None, str | None]:
    """(données, erreur) ; POST JSON si `body` est donné. Cache 24 h partagé par les modules company_*."""
    key = url + "?" + json.dumps(params or {}, sort_keys=True) + json.dumps(body or {}, sort_keys=True)
    cached = await store.cache_get(CACHE_NS, key)
    if cached is not None:
        return cached, None
    try:
        if body is not None:
            r = await client.post(url, json=body, timeout=timeout, headers=HEADERS)
        else:
            r = await get_with_retry(client, url, timeout=timeout, params=params, headers=HEADERS)
    except httpx.HTTPError as e:
        return None, type(e).__name__
    if r.status_code == 429:
        return None, "HTTP 429 (rate limit)"
    if r.status_code != 200:
        return None, f"HTTP {r.status_code}"
    try:
        data = r.json()
    except ValueError:
        return None, "réponse non JSON"
    await store.cache_set(CACHE_NS, key, data, TTL)
    return data, None


def norm(text: str | None) -> str:
    """Casse, accents et ponctuation ignorés : « Société Fictive, S.A. » -> « societe fictive s a »."""
    t = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode().lower()
    return " ".join("".join(c if c.isalnum() else " " for c in t).split())


@dataclass
class Lookup:
    company: dict | None = None  # fiche retenue (SIREN connu, ou nom libre au nom exact unique)
    candidates: list[dict] = field(default_factory=list)  # nom libre : premières réponses de l'API
    error: str | None = None


async def lookup(client: httpx.AsyncClient, query: Query) -> Lookup:
    if query.siren:
        # avec un SIRET, l'établissement visé revient dans « matching_etablissements »
        data, err = await fetch_json(client, API, params={"q": query.siret or query.siren, "per_page": "1"})
        if err:
            return Lookup(error=err)
        hits = [c for c in (data or {}).get("results") or [] if c.get("siren") == query.siren]
        return Lookup(company=hits[0] if hits else None)
    data, err = await fetch_json(client, API, params={"q": query.value, "per_page": str(MAX_CANDIDATES)})
    if err:
        return Lookup(error=err)
    results = (data or {}).get("results") or []
    target = norm(query.value)
    exact = [c for c in results if target and target in
             {norm(c.get("nom_complet")), norm(c.get("nom_raison_sociale")), norm(c.get("sigle"))}]
    return Lookup(company=exact[0] if len(exact) == 1 else None, candidates=results[:MAX_CANDIDATES])


@dataclass
class Target:
    siren: str | None
    name: str | None  # dénomination (pour les sources qui cherchent par nom)
    company: dict | None
    error: str | None = None  # erreur réseau de la résolution
    ambiguous: bool = False  # nom libre sans entreprise unique au nom exact


async def resolve(client: httpx.AsyncClient, query: Query) -> Target:
    """SIREN et dénomination visés. Un SIREN saisi n'a pas besoin de l'API pour être utilisé."""
    if query.siren:
        found = await lookup(client, query)
        c = found.company or {}
        return Target(query.siren, c.get("nom_raison_sociale") or c.get("nom_complet"), found.company)
    found = await lookup(client, query)
    if found.error:
        return Target(None, query.value, None, error=found.error)
    if not found.company:
        return Target(None, query.value, None, ambiguous=True)
    c = found.company
    return Target(c.get("siren"), c.get("nom_raison_sociale") or c.get("nom_complet"), c)


def annuaire_url(siren: str | None) -> str | None:
    return f"{ANNUAIRE}{siren}" if siren else None


NEED_SIREN = ("SIREN requis : aucune entreprise unique ne porte exactement ce nom ; "
              "relancez avec le SIREN (voir le registre des entreprises)")


def info(module: str, platform: str, exists: bool | None, url: str | None, domain: str,
         data: dict | None = None, error: str | None = None) -> Result:
    """Résultat de renseignement (jamais un verdict sur une personne)."""
    return Result(module=module, platform=platform, exists=exists, url=url, domain=domain, category="info",
                  data=data or {}, error=error)


def unresolved(module: str, platform: str, url: str | None, domain: str, target: Target) -> list[Result]:
    """Entrée sans SIREN exploitable : erreur réseau, ou nom libre ambigu (action : saisir le SIREN)."""
    if target.error:
        return [info(module, platform, None, url, domain, error=f"registre des entreprises : {target.error}")]
    r = info(module, platform, None, url, domain, error=NEED_SIREN)
    r.status_detail = "action_required"
    return [r]

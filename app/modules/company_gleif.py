"""Entreprise / SIREN -> identifiant LEI (GLEIF, base mondiale des entités juridiques, sans clé).

API : GET https://api.gleif.org/api/v1/lei-records?filter[entity.registeredAs]=<SIREN>
Testé le 2026-12-09 : le numéro d'immatriculation est stocké tel que déclaré, collé (« 380129866 ») ou groupé
(« 542 051 180 ») : les deux formes sont demandées en une requête (valeurs séparées par une virgule), limitées
à la juridiction FR. SIREN inventé -> 0 résultat. Relations : /lei-records/<LEI>/ultimate-parent (404 s'il n'y
en a pas) et /direct-children (meta.pagination.total = nombre de filiales directes déclarées).
"""
from __future__ import annotations

import asyncio

import httpx

from app.core.company import fetch_json, info, resolve, unresolved
from app.core.models import InputType, Query, Result
from app.core.registry import module

NAME = "company_gleif"
PLATFORM = "GLEIF : identifiant LEI"
DOMAIN = "gleif.org"
API = "https://api.gleif.org/api/v1/lei-records"
SEARCH = "https://search.gleif.org/"
MAX_CHILDREN = 5


def siren_forms(siren: str) -> str:
    return f"{siren},{siren[:3]} {siren[3:6]} {siren[6:]}"


def _address(a: dict | None) -> str | None:
    if not a:
        return None
    parts = [" ".join(a.get("addressLines") or []), a.get("postalCode"), a.get("city"), a.get("country")]
    return " ".join(p for p in parts if p) or None


def describe(record: dict) -> dict:
    a = record.get("attributes") or {}
    e = a.get("entity") or {}
    reg = a.get("registration") or {}
    return {
        "_kind": "company_lei", "lei": a.get("lei") or record.get("id"),
        "denomination": (e.get("legalName") or {}).get("name"), "immatriculation": e.get("registeredAs"),
        "statut_entite": e.get("status"), "statut_lei": reg.get("status"),
        "forme_juridique": (e.get("legalForm") or {}).get("id"), "juridiction": e.get("jurisdiction"),
        "adresse_legale": _address(e.get("legalAddress")), "siege": _address(e.get("headquartersAddress")),
        "premiere_immatriculation_lei": (reg.get("initialRegistrationDate") or "")[:10] or None,
        "mise_a_jour": (reg.get("lastUpdateDate") or "")[:10] or None,
        "renouvellement": (reg.get("nextRenewalDate") or "")[:10] or None,
    }


async def relations(client: httpx.AsyncClient, lei: str) -> dict:
    """Société mère ultime et filiales directes déclarées ; une relation absente (404) n'est pas une erreur."""
    (parent, _), (children, _) = await asyncio.gather(
        fetch_json(client, f"{API}/{lei}/ultimate-parent"),
        fetch_json(client, f"{API}/{lei}/direct-children", params={"page[size]": str(MAX_CHILDREN)}),
    )
    out: dict = {}
    if parent and parent.get("data"):
        p = parent["data"]
        out["societe_mere_ultime"] = f"{(p['attributes']['entity'].get('legalName') or {}).get('name')} (LEI {p['id']})"
    if children and children.get("data"):
        total = ((children.get("meta") or {}).get("pagination") or {}).get("total") or len(children["data"])
        out["filiales_directes"] = total
        out["exemples_de_filiales"] = [(c["attributes"]["entity"].get("legalName") or {}).get("name")
                                       for c in children["data"]]
    return out


@module(name=NAME, inputs={InputType.COMPANY}, timeout=20,
        description="Entreprise / SIREN : identifiant LEI, adresses, société mère et filiales déclarées (GLEIF)")
async def run(query: Query, client: httpx.AsyncClient) -> list[Result]:
    target = await resolve(client, query)
    if not target.siren:
        return unresolved(NAME, PLATFORM, SEARCH, DOMAIN, target)
    data, err = await fetch_json(client, API, params={"filter[entity.registeredAs]": siren_forms(target.siren),
                                                      "filter[entity.jurisdiction]": "FR"})
    if err:
        return [info(NAME, PLATFORM, None, SEARCH, DOMAIN, error=err)]
    records = (data or {}).get("data") or []
    if not records:
        return [info(NAME, PLATFORM, False, SEARCH, DOMAIN,
                     data={"note": "aucun LEI pour ce SIREN (fréquent hors marchés financiers)"})]
    out = []
    for rec in records:
        d = describe(rec)
        d.update(await relations(client, d["lei"]))
        out.append(info(NAME, f"GLEIF : {d['denomination'] or d['lei']}", True,
                        f"https://search.gleif.org/#/record/{d['lei']}", DOMAIN, data=d))
    return out

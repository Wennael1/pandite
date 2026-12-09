"""Entreprise / SIREN -> marchés publics français dont elle est titulaire (DECP, données essentielles, sans clé).

API Opendatasoft du ministère de l'Économie, jeu « decp-v3-marches-valides » :
https://data.economie.gouv.fr/api/explore/v2.1/catalog/datasets/decp-v3-marches-valides/records
Testé le 2026-12-09 : titulaire_id_1 et titulaire_id_3 sont des ENTIERS (SIRET sans zéro initial),
titulaire_id_2 du texte ; startswith() est refusé sur un entier : on cherche donc la plage
[SIREN×10⁵, SIREN×10⁵ + 99999] (tous les SIRET de l'entreprise) ou le SIREN seul. 1 199 marchés pour une grande
entreprise cotée (2014 à 2023 dans ce jeu) ; SIREN inventé -> 0. La somme des montants n'est pas affichée :
elle additionne des maxima d'accords-cadres et n'a pas de sens (24 Md€ dans le test).
"""
from __future__ import annotations

import asyncio

import httpx

from app.core.company import fetch_json, info, resolve, unresolved
from app.core.models import InputType, Query, Result
from app.core.registry import module

NAME = "company_decp"
PLATFORM = "DECP : marchés publics (titulaire)"
DOMAIN = "data.economie.gouv.fr"
API = "https://data.economie.gouv.fr/api/explore/v2.1/catalog/datasets/decp-v3-marches-valides/records"
LIMIT = 10
SELECT = "id,objet,montant,datenotification,acheteur_nom,acheteur_id,titulaire_id_1,nature,procedure,dureemois"


def table_url(siren: str) -> str:
    return f"https://data.economie.gouv.fr/explore/dataset/decp-v3-marches-valides/table/?q={siren}"


def where_clause(siren: str) -> str:
    lo, hi = int(siren) * 100000, int(siren) * 100000 + 99999
    n = int(siren)
    return (f"(titulaire_id_1>={lo} and titulaire_id_1<={hi}) or titulaire_id_1={n} "
            f'or startswith(titulaire_id_2,"{siren}") '
            f"or (titulaire_id_3>={lo} and titulaire_id_3<={hi}) or titulaire_id_3={n}")


def summarize(r: dict) -> str:
    parts = [r.get("datenotification"), r.get("acheteur_nom") or (f"acheteur {r['acheteur_id']}" if r.get("acheteur_id") else None),
             r.get("objet"), r.get("procedure")]
    if r.get("montant") is not None:
        try:
            parts.append(f"{float(r['montant']):,.0f} € (montant déclaré)".replace(",", " "))
        except (TypeError, ValueError):
            pass
    return " · ".join(str(p) for p in parts if p)


@module(name=NAME, inputs={InputType.COMPANY}, timeout=20,
        description="Entreprise / SIREN : marchés publics français dont elle est titulaire (DECP, données essentielles)")
async def run(query: Query, client: httpx.AsyncClient) -> list[Result]:
    target = await resolve(client, query)
    if not target.siren:
        return unresolved(NAME, PLATFORM, "https://data.economie.gouv.fr/", DOMAIN, target)
    where = where_clause(target.siren)
    url = table_url(target.siren)
    (rows, err), (stats, _) = await asyncio.gather(
        fetch_json(client, API, params={"where": where, "select": SELECT, "order_by": "datenotification desc",
                                        "limit": str(LIMIT)}),
        fetch_json(client, API, params={"where": where, "select": "min(datenotification) as debut, "
                                                                  "max(datenotification) as fin"}),
    )
    if err:
        return [info(NAME, PLATFORM, None, url, DOMAIN, error=err)]
    results = (rows or {}).get("results") or []
    total = (rows or {}).get("total_count") or len(results)
    if not results:
        return [info(NAME, PLATFORM, False, url, DOMAIN,
                     data={"note": "aucun marché public déclaré avec ce SIREN comme titulaire"})]
    data = {"_kind": "company_procurement", "marches": total, "derniers_marches": [summarize(r) for r in results]}
    period = ((stats or {}).get("results") or [{}])[0]
    if period.get("debut") and period.get("fin"):
        data["periode"] = f"{period['debut'][:10]} → {period['fin'][:10]}"
    return [info(NAME, PLATFORM, True, url, DOMAIN, data=data)]

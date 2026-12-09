"""Entreprise / SIREN -> avis BOAMP qui citent le SIREN (Bulletin officiel des annonces des marchés publics).

API Opendatasoft de la DILA, jeu « boamp », sans clé :
https://boamp-datadila.opendatasoft.com/api/explore/v2.1/catalog/datasets/boamp/records
Testé le 2026-12-09 : le SIREN n'a pas de champ dédié (« titulaire » ne contient que des noms) ; il figure
dans le texte structuré de l'avis (champ « donnees »). La recherche plein texte where="<SIREN>" trouve 170 avis
pour une grande entreprise cotée (résultats de marché surtout) ; SIREN inventé -> 0. Un SIRET exact peut être
cherché de la même façon. Le SIREN peut aussi être celui d'un acheteur : l'avis est listé tel quel.
"""
from __future__ import annotations

import httpx

from app.core.company import fetch_json, info, resolve, unresolved
from app.core.models import InputType, Query, Result
from app.core.registry import module

NAME = "company_boamp"
PLATFORM = "BOAMP : marchés publics français"
DOMAIN = "boamp.fr"
API = "https://boamp-datadila.opendatasoft.com/api/explore/v2.1/catalog/datasets/boamp/records"
LIMIT = 10
SELECT = "idweb,objet,dateparution,nomacheteur,titulaire,nature_libelle,url_avis"


def search_url(term: str) -> str:
    return f"https://www.boamp.fr/pages/recherche/?q={term}"


def summarize(r: dict) -> str:
    titulaires = r.get("titulaire") or []
    parts = [r.get("dateparution"), r.get("nature_libelle"), r.get("nomacheteur"), r.get("objet"),
             f"titulaire(s) : {', '.join(titulaires)}" if titulaires else None]
    text = " · ".join(p for p in parts if p)
    return f"{text} — {r['url_avis']}" if r.get("url_avis") else text


@module(name=NAME, inputs={InputType.COMPANY}, timeout=20,
        description="Entreprise / SIREN : avis de marchés publics français citant le SIREN (BOAMP, DILA)")
async def run(query: Query, client: httpx.AsyncClient) -> list[Result]:
    target = await resolve(client, query)
    if not target.siren:
        return unresolved(NAME, PLATFORM, "https://www.boamp.fr/", DOMAIN, target)
    where = f'"{target.siren}"' + (f' or "{query.siret}"' if query.siret else "")
    data, err = await fetch_json(client, API, params={"where": where, "select": SELECT,
                                                      "order_by": "dateparution desc", "limit": str(LIMIT)})
    url = search_url(target.siren)
    if err:
        return [info(NAME, PLATFORM, None, url, DOMAIN, error=err)]
    rows = (data or {}).get("results") or []
    total = (data or {}).get("total_count") or len(rows)
    if not rows:
        return [info(NAME, PLATFORM, False, url, DOMAIN, data={"note": "aucun avis BOAMP ne cite ce SIREN"})]
    return [info(NAME, PLATFORM, True, url, DOMAIN, data={
        "_kind": "company_procurement", "avis": total, "derniers_avis": [summarize(r) for r in rows],
        "note": "avis citant le SIREN (titulaire le plus souvent, parfois acheteur)",
    })]

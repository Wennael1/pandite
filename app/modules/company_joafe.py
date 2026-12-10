"""Entreprise / SIREN -> annonces au Journal officiel des associations (JOAFE, DILA, sans clé).

API Opendatasoft, jeu « jo_associations » :
https://journal-officiel-datadila.opendatasoft.com/api/explore/v2.1/catalog/datasets/jo_associations/records
Testé le 2026-12-09 : une annonce porte soit le numéro RNA (numero_rna : création, modification, dissolution),
soit le SIREN (dca_siren : dépôt des comptes annuels). Le RNA vient de la fiche du registre des entreprises
(complements.identifiant_association). « W000000000 » est un RNA de remplissage partagé par des dizaines
d'organismes : il est ignoré. Association de test -> 14 annonces (11 comptes, 3 modifications) ; SIREN inventé
-> 0. Une entreprise qui n'est pas une association n'a normalement aucune annonce.
"""
from __future__ import annotations

from urllib.parse import quote

import httpx

from app.core.company import fetch_json, info, resolve, unresolved
from app.core.models import InputType, Query, Result
from app.core.registry import module

NAME = "company_joafe"
PLATFORM = "JOAFE : annonces des associations"
DOMAIN = "journal-officiel.gouv.fr"
API = "https://journal-officiel-datadila.opendatasoft.com/api/explore/v2.1/catalog/datasets/jo_associations/records"
LIMIT = 10
SELECT = ("dateparution,annonce_type_facette,numero_rna,titre,titre_nouveau,objet,departement_libelle,"
          "dca_siren,dca_datecloture,siteweb")


def search_url(term: str) -> str:
    return f"https://www.journal-officiel.gouv.fr/pages/associations-recherche/?q={quote(term)}"


def rna_of(company: dict | None) -> str | None:
    rna = ((company or {}).get("complements") or {}).get("identifiant_association")
    return rna if rna and rna.strip("W0") else None


def is_association(company: dict | None) -> bool | None:
    if not company:
        return None
    comp = company.get("complements") or {}
    return bool(comp.get("est_association") or str(company.get("nature_juridique") or "").startswith(("92", "93")))


def summarize(r: dict) -> str:
    kind = " / ".join((r.get("annonce_type_facette") or "").split("/")[1:2]) or None
    parts = [r.get("dateparution"), kind, r.get("titre_nouveau") or r.get("titre"), r.get("departement_libelle")]
    if r.get("dca_datecloture"):
        parts.append(f"exercice clos le {r['dca_datecloture'][:10]}")
    if r.get("objet"):
        parts.append(r["objet"][:300])
    return " · ".join(p for p in parts if p)


@module(name=NAME, inputs={InputType.COMPANY}, timeout=20,
        description="Entreprise / SIREN : annonces au Journal officiel des associations (création, modification, comptes)")
async def run(query: Query, client: httpx.AsyncClient) -> list[Result]:
    target = await resolve(client, query)
    if not target.siren:
        return unresolved(NAME, PLATFORM, search_url(query.value), DOMAIN, target)
    rna = rna_of(target.company)
    where = f'dca_siren="{target.siren}"' + (f' or numero_rna="{rna}"' if rna else "")
    url = search_url(rna or target.siren)
    data, err = await fetch_json(client, API, params={"where": where, "select": SELECT,
                                                      "order_by": "dateparution desc", "limit": str(LIMIT)})
    if err:
        return [info(NAME, PLATFORM, None, url, DOMAIN, error=err)]
    rows = (data or {}).get("results") or []
    total = (data or {}).get("total_count") or len(rows)
    if not rows:
        note = ("pas une association : aucune annonce attendue" if is_association(target.company) is False
                else "aucune annonce pour ce SIREN" + (f" ni ce RNA ({rna})" if rna else ""))
        return [info(NAME, PLATFORM, False, url, DOMAIN, data={"note": note})]
    sites = list(dict.fromkeys(r["siteweb"] for r in rows if r.get("siteweb")))
    return [info(NAME, PLATFORM, True, url, DOMAIN, data={
        "_kind": "company_association", "rna": rna, "annonces": total,
        "dernieres_annonces": [summarize(r) for r in rows], "sites_declares": sites,
    })]

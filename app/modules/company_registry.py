"""Entreprise / SIREN -> fiche du registre national (API Recherche d'entreprises, DINUM, sans clé).

Même API que app/modules/name_companies.py (https://recherche-entreprises.api.gouv.fr/search, paramètre q).
Testé le 2026-12-09 : une grande entreprise cotée -> 1 résultat (identité, siège, dirigeants publiés, nombre
d'établissements, finances, TVA) ; un SIREN inventé à clé valide -> 0 résultat. Avec un SIRET, l'établissement
correspondant est dans « matching_etablissements ».

SIREN / SIRET : une fiche (ou « absent du registre »). Nom libre (type forcé) : les 5 premières entreprises
proposées par l'API, à départager par l'utilisateur (relancer avec le SIREN). Statut « info » : renseignements
publics, aucun verdict ; la date de naissance des dirigeants est publiée réduite au mois et à l'année.
"""
from __future__ import annotations

from urllib.parse import quote

import httpx

from app.core.company import annuaire_url, info, lookup
from app.core.models import InputType, Query, Result
from app.core.registry import module

NAME = "company_registry"
PLATFORM = "Registre des entreprises"
DOMAIN = "data.gouv.fr"
MAX_DIRIGEANTS = 15

# tranches d'effectif INSEE
EFFECTIF = {"NN": "non employeur", "00": "0 salarié", "01": "1 ou 2", "02": "3 à 5", "03": "6 à 9", "11": "10 à 19",
            "12": "20 à 49", "21": "50 à 99", "22": "100 à 199", "31": "200 à 249", "32": "250 à 499",
            "41": "500 à 999", "42": "1 000 à 1 999", "51": "2 000 à 4 999", "52": "5 000 à 9 999",
            "53": "10 000 et plus"}
CATEGORIE = {"PME": "PME", "ETI": "entreprise de taille intermédiaire", "GE": "grande entreprise"}
# formes juridiques les plus courantes (nomenclature INSEE) ; les autres restent en code
NATURE = {"1000": "entrepreneur individuel", "5499": "SARL", "5498": "EURL", "5710": "SAS", "5720": "SASU",
          "5599": "SA à conseil d'administration", "5699": "SA à directoire", "6540": "SCI",
          "9220": "association déclarée", "9300": "fondation"}


def _date_fr(d: str | None) -> str | None:
    return f"{d[8:10]}/{d[5:7]}/{d[:4]}" if d and len(d) >= 10 else d


def _dirigeant(d: dict) -> str:
    if d.get("type_dirigeant") == "personne morale":
        who = d.get("denomination") or "?"
        if d.get("siren"):
            who += f" (SIREN {d['siren']})"
    else:
        who = " ".join(x for x in (d.get("prenoms"), d.get("nom")) if x) or "?"
        if d.get("date_de_naissance") and len(d["date_de_naissance"]) >= 7:
            who += f", né(e) en {d['date_de_naissance'][5:7]}/{d['date_de_naissance'][:4]}"
    return f"{who} — {d['qualite']}" if d.get("qualite") else who


def _etat(c: dict) -> str:
    if c.get("etat_administratif") == "C":
        return f"cessée le {_date_fr(c['date_fermeture'])}" if c.get("date_fermeture") else "cessée"
    return "active"


def describe(c: dict, siret: str | None = None) -> dict:
    """Fiche de l'API -> données affichées (clés en français, valeurs vides omises par l'interface)."""
    siege = c.get("siege") or {}
    comp = c.get("complements") or {}
    nature = c.get("nature_juridique")
    data = {
        "_kind": "company",
        "denomination": c.get("nom_complet"), "sigle": c.get("sigle"), "siren": c.get("siren"),
        "etat": _etat(c), "date_creation": _date_fr(c.get("date_creation")),
        "forme_juridique": f"{NATURE[nature]} ({nature})" if nature in NATURE else nature,
        "activite": c.get("activite_principale"),
        "categorie": CATEGORIE.get(c.get("categorie_entreprise") or "", c.get("categorie_entreprise")),
        "effectif": EFFECTIF.get(c.get("tranche_effectif_salarie") or ""),
        "siege": siege.get("adresse"), "siret_siege": siege.get("siret"),
        "etablissements": (f"{c.get('nombre_etablissements_ouverts') or 0} ouverts sur "
                           f"{c.get('nombre_etablissements') or 0}") if c.get("nombre_etablissements") else None,
        "tva": c.get("tva"),
        "dirigeants": [_dirigeant(d) for d in (c.get("dirigeants") or [])[:MAX_DIRIGEANTS]],
    }
    rna = comp.get("identifiant_association")
    if rna and rna.strip("W0"):
        data["rna"] = rna
    finances = c.get("finances") or {}
    if finances:
        year = max(finances)
        f = finances[year] or {}
        data["finances"] = f"{year} : chiffre d'affaires {f.get('ca')} €, résultat net {f.get('resultat_net')} €"
    labels = [label for key, label in (("est_ess", "ESS"), ("est_societe_mission", "société à mission"),
                                       ("est_association", "association"), ("est_service_public", "service public"),
                                       ("est_entrepreneur_individuel", "entrepreneur individuel"))
              if comp.get(key)]
    if labels:
        data["qualites"] = labels
    if len(c.get("dirigeants") or []) > MAX_DIRIGEANTS:
        data["note"] = f"{len(c['dirigeants'])} dirigeants publiés : les {MAX_DIRIGEANTS} premiers sont listés"
    if siret:
        etab = next((e for e in c.get("matching_etablissements") or [] if e.get("siret") == siret), None)
        if etab:
            data["etablissement"] = {
                "siret": siret, "adresse": etab.get("adresse"), "siege": bool(etab.get("est_siege")),
                "etat": "fermé" if etab.get("etat_administratif") == "F" else "ouvert",
                "creation": _date_fr(etab.get("date_creation")),
            }
        else:
            data["note"] = "SIRET absent des établissements publiés (fermé, non diffusible ou inconnu)"
    return data


@module(name=NAME, inputs={InputType.COMPANY}, timeout=20,
        description="Entreprise / SIREN : identité, état, dirigeants publiés, établissements (API Recherche d'entreprises)")
async def run(query: Query, client: httpx.AsyncClient) -> list[Result]:
    search_url = f"https://annuaire-entreprises.data.gouv.fr/rechercher?terme={quote(query.value)}"
    found = await lookup(client, query)
    if found.error:
        return [info(NAME, PLATFORM, None, search_url, DOMAIN, error=found.error)]
    if query.siren:
        if not found.company:
            return [info(NAME, PLATFORM, False, search_url, DOMAIN,
                         data={"note": "SIREN absent du registre public (inconnu ou non diffusible)"})]
        c = found.company
        return [info(NAME, f"{PLATFORM} : {c.get('nom_complet') or query.siren}", True, annuaire_url(c.get("siren")),
                     DOMAIN, data=describe(c, query.siret))]
    if not found.candidates:
        return [info(NAME, PLATFORM, False, search_url, DOMAIN, data={"note": "aucune entreprise pour ce nom"})]
    out = []
    for i, c in enumerate(found.candidates):
        data = describe(c)
        data.update(_kind="company_candidate", rang=i + 1,
                    note="nom saisi : entreprise unique au nom exact" if c is found.company
                    else "proposition de l'API pour ce nom : vérifier le SIREN")
        out.append(info(NAME, f"{PLATFORM} : {c.get('nom_complet') or c.get('siren')}", True,
                        annuaire_url(c.get("siren")) or search_url, DOMAIN, data=data))
    return out

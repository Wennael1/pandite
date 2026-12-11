"""Historique des unités légales et liens de succession des établissements."""
from __future__ import annotations

import asyncio

import httpx

from app.core.company import annuaire_url, info, resolve, unresolved
from app.core.models import InputType, Query, Result
from app.core.registry import module
from app.modules._personal_sources import CredentialsError, consult, key_required, personal_key

# vérifié sur la documentation du 2026-12-11 et par curl sans clé (401)
# https://www.insee.fr/fr/information/3591226 — API Sirene, services Siren et Liens de succession.
MODULE = "company_sirene"
PLATFORM = "INSEE Sirene"
DOMAIN = "insee.fr"
API = "https://api.insee.fr/api-sirene/3.11"
PREDECESSOR = "siretEtablissementPredecesseur"
SUCCESSOR = "siretEtablissementSuccesseur"


def _periods(payload: dict) -> dict:
    unit = payload["uniteLegale"]
    periods = [{
        "début": p.get("dateDebut"),
        "fin": p.get("dateFin"),
        "dénomination": p.get("denominationUniteLegale"),
        "activité": p.get("activitePrincipaleUniteLegale"),
        "nomenclature": p.get("nomenclatureActivitePrincipaleUniteLegale"),
        "état": {"A": "active", "C": "cessée"}.get(p.get("etatAdministratifUniteLegale"),
                                                 p.get("etatAdministratifUniteLegale")),
    } for p in unit["periodesUniteLegale"]]
    return {"siren": unit["siren"], "périodes": periods}


def _links(payload: dict, identifier: str) -> dict:
    rows = [{
        "prédécesseur": row[PREDECESSOR],
        "successeur": row[SUCCESSOR],
        "date": row.get("dateLienSuccession"),
        "transfert de siège": row.get("transfertSiege"),
        "continuité économique": row.get("continuiteEconomique"),
    } for row in payload["liensSuccession"]
        if row[PREDECESSOR].startswith(identifier) or row[SUCCESSOR].startswith(identifier)]
    total = payload["header"]["total"]
    return {"liens de succession": rows, "total INSEE": total, "extrait": total > len(rows)}


@module(name=MODULE, inputs={InputType.COMPANY}, timeout=24, account=MODULE,
        description="INSEE Sirene : périodes de l’entreprise et liens de succession des établissements")
async def run(query: Query, client: httpx.AsyncClient) -> list[Result]:
    key = personal_key(MODULE)
    if not key:
        return [key_required(info(MODULE, PLATFORM, None, None, DOMAIN), MODULE)]

    siren = query.siren
    if not siren:
        target = await resolve(client, query)
        siren = target.siren
        if not siren:
            return unresolved(MODULE, PLATFORM, None, DOMAIN, target)

    identifier = query.siret or siren
    pattern = identifier if query.siret else f"{siren}*"
    urls = (f"{API}/siren/{siren}", str(httpx.URL(f"{API}/siret/liensSuccession", params={
        "q": f"{PREDECESSOR}:{pattern} OR {SUCCESSOR}:{pattern}", "nombre": 20,
    })))

    async def read(url: str, periods: bool) -> Result:
        label = "Périodes" if periods else "Successions"
        result = info(MODULE, f"{PLATFORM} · {label}", None, annuaire_url(siren), DOMAIN)
        result.evidence_url = url

        async def fetch() -> dict | None:
            response = await client.get(url, headers={"X-INSEE-Api-Key-Integration": key, "Accept": "application/json"},
                                        follow_redirects=False, timeout=8)
            if response.status_code == 404:
                return None if periods else {"liens de succession": [], "total INSEE": 0}
            if response.status_code == 403:
                raise CredentialsError()
            response.raise_for_status()
            return _periods(response.json()) if periods else _links(response.json(), identifier)

        return await consult(result, MODULE, key, url, 15, 60, fetch, per_key=True)

    return list(await asyncio.gather(read(urls[0], True), read(urls[1], False)))

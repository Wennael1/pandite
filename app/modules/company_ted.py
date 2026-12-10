"""Entreprise / SIREN -> marchés publics européens attribués (TED, Journal officiel de l'UE, sans clé).

API : POST https://api.ted.europa.eu/v3/notices/search, corps JSON {query, fields, limit}.
Testé le 2026-12-09 : « winner-identifier = <SIREN> » ne trouve que les avis où le SIREN seul est déclaré ;
les attributaires sont souvent déclarés par SIRET (14 chiffres) : la requête « winner-identifier IN (<SIREN>
<SIREN>*) » couvre les deux (56 avis pour une grande entreprise cotée, 6 pour le SIREN seul). SIREN inventé
-> totalNoticeCount 0. Un identifiant mal saisi par l'acheteur (« 388734 56800495 ») n'est pas retrouvé.
Les avis listent tous les attributaires du marché, pas seulement l'entreprise visée.
"""
from __future__ import annotations

import httpx

from app.core.company import fetch_json, info, resolve, unresolved
from app.core.models import InputType, Query, Result
from app.core.registry import module

NAME = "company_ted"
PLATFORM = "TED : marchés publics européens"
DOMAIN = "ted.europa.eu"
API = "https://api.ted.europa.eu/v3/notices/search"
HOME = "https://ted.europa.eu/fr/"
FIELDS = ["publication-number", "publication-date", "notice-type", "title-proc", "buyer-name", "buyer-country",
          "winner-name", "winner-identifier", "total-value", "total-value-cur"]
LIMIT = 10


def notice_url(number: str) -> str:
    return f"https://ted.europa.eu/fr/notice/-/detail/{number}"


def _lang(value, prefer=("fra", "eng")):
    """Champ multilingue TED ({"fra": "…"} ou {"fra": ["…"]}) -> texte, en français si possible."""
    if not isinstance(value, dict) or not value:
        return value
    v = next((value[k] for k in prefer if k in value), next(iter(value.values())))
    return ", ".join(dict.fromkeys(v)) if isinstance(v, list) else v


def summarize(n: dict) -> str:
    parts = [(n.get("publication-date") or "")[:10], _lang(n.get("buyer-name")), _lang(n.get("title-proc"))]
    if n.get("total-value"):
        cur = (n.get("total-value-cur") or ["EUR"])[0]
        try:
            parts.append(f"{float(n['total-value']):,.0f} {cur}".replace(",", " "))
        except (TypeError, ValueError):
            pass
    winners = _lang(n.get("winner-name"))
    if winners:
        parts.append(f"attributaire(s) : {winners}")
    return " · ".join(p for p in parts if p) + f" — {notice_url(n['publication-number'])}"


@module(name=NAME, inputs={InputType.COMPANY}, timeout=25,
        description="Entreprise / SIREN : marchés publics européens attribués (TED, Journal officiel de l'UE)")
async def run(query: Query, client: httpx.AsyncClient) -> list[Result]:
    target = await resolve(client, query)
    if not target.siren:
        return unresolved(NAME, PLATFORM, HOME, DOMAIN, target)
    body = {"query": f"winner-identifier IN ({target.siren} {target.siren}*) SORT BY publication-date DESC",
            "fields": FIELDS, "limit": LIMIT}
    data, err = await fetch_json(client, API, body=body, timeout=15)
    if err:
        return [info(NAME, PLATFORM, None, HOME, DOMAIN, error=err)]
    notices = (data or {}).get("notices") or []
    total = (data or {}).get("totalNoticeCount") or len(notices)
    if not notices:
        return [info(NAME, PLATFORM, False, HOME, DOMAIN,
                     data={"note": "aucun avis d'attribution TED pour ce SIREN ou ses SIRET"})]
    return [info(NAME, PLATFORM, True, notice_url(notices[0]["publication-number"]), DOMAIN, data={
        "_kind": "company_procurement", "avis": total,
        "derniers_avis": [summarize(n) for n in notices],
        "note": "un avis peut citer plusieurs attributaires",
    })]

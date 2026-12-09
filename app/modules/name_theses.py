"""Nom + prénom -> personnes liées aux thèses françaises (theses.fr, ABES : auteurs, directeurs, jurys).

Source : API publique de theses.fr, sans clé.
GET https://theses.fr/api/v1/personnes/recherche/?q=<prénom nom>&debut=0&nombre=N (testé le 2026-12-09) :
{"totalHits", "personnes": [{"id" (PPN IdRef), "nom", "prenom", "roles": {"Auteur / Autrice": n, ...},
"theses": [identifiants], "disciplines": [...], "etablissements": [...], "has_idref"}]}.
La recherche est approchante (d'autres noms reviennent) : seuls les noms exacts sont gardés. La fiche est
https://theses.fr/<id>.

Fiabilité : nom exact seulement (app/core/names.name_match) ; chaque candidat reste « possible ».
"""
from __future__ import annotations

import re

import httpx

from app.core.http import PANDITE_UA, get_with_retry
from app.core.models import InputType, Query, Result
from app.core.names import EXACT, classify_keyword, name_match, normalize, score_candidate, split_name
from app.core.registry import module

NAME = "name_theses"
API = "https://theses.fr/api/v1/personnes/recherche/"
PLATFORM = "theses.fr"
HEADERS = {"Accept": "application/json", "User-Agent": PANDITE_UA}
PAGE = 50
PERSON_ID = re.compile(r"[0-9]{8}[0-9X]|[A-Za-z0-9_-]{6,40}")


def _strings(value) -> list[str]:
    return [v for v in value if isinstance(v, str)] if isinstance(value, list) else []


def extract(full_name: str, people: list, kw: dict) -> list[dict]:
    out = []
    for p in people:
        if not isinstance(p, dict) or not isinstance(p.get("id"), str) or not PERSON_ID.fullmatch(p["id"]):
            continue
        if name_match(full_name, str(p.get("prenom") or ""), str(p.get("nom") or "")) != EXACT:
            continue
        roles = {k: v for k, v in (p.get("roles") or {}).items() if isinstance(k, str) and type(v) is int} \
            if isinstance(p.get("roles"), dict) else {}
        etablissements = _strings(p.get("etablissements"))
        hit = None
        if kw.get("commune"):
            c = re.compile(rf"\b{re.escape(normalize(kw['commune']))}\b")
            hit = any(c.search(normalize(e)) for e in etablissements) or None
        score, criteria = score_candidate(EXACT, keyword_hit=hit)
        out.append({"id": p["id"], "prenom": p.get("prenom"), "nom": p.get("nom"), "roles": roles,
                    "theses": len(_strings(p.get("theses"))), "disciplines": _strings(p.get("disciplines")),
                    "etablissements": etablissements, "score": score, "criteria": criteria})
    out.sort(key=lambda c: (-c["score"], -c["theses"]))
    return out


@module(name=NAME, inputs={InputType.NAME}, timeout=20,
        description="Nom + prénom : auteurs, directeurs et membres de jury de thèses (theses.fr)")
async def run(query: Query, client: httpx.AsyncClient) -> list[Result]:
    base = dict(module=NAME, platform=PLATFORM, url="https://theses.fr/", domain="theses.fr", category="info")
    if not split_name(query.value):
        return [Result(**base, exists=None, error="prénom + nom requis pour theses.fr")]
    try:
        r = await get_with_retry(client, API, headers=HEADERS, timeout=12, follow_redirects=False,
                                 params={"q": query.value, "debut": 0, "nombre": PAGE})
        body = r.json() if r.status_code == 200 else None
    except httpx.HTTPError as e:
        return [Result(**base, exists=None, error=f"theses.fr : {type(e).__name__}")]
    except ValueError:
        body = None
    if not isinstance(body, dict) or not isinstance(body.get("personnes"), list):
        return [Result(**base, exists=None, error=f"theses.fr : réponse inattendue (HTTP {r.status_code})")]
    candidates = extract(query.value, body["personnes"], classify_keyword(query.keyword))
    if not candidates:
        return [Result(**base, exists=False, data={"kind": "name_candidate_summary", "candidates": 0})]
    return [Result(**{**base, "platform": f"theses.fr : {c['prenom']} {c['nom']}", "url": f"https://theses.fr/{c['id']}"},
                   exists=True,
                   data={"kind": "name_candidate", "source": "theses.fr", **c, "rang": i + 1, "candidats": len(candidates)},
                   confirmation="possible",
                   confirmation_reason="même nom dans theses.fr : un homonyme reste possible")
            for i, c in enumerate(candidates)]

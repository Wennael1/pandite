"""Nom + prénom -> notices d'autorité personne IdRef (ABES : auteurs, chercheurs, directeurs de thèse).

Source : API Solr publique d'IdRef, sans clé. Documentation : https://documentation.abes.fr/aideidrefdeveloppeur/
GET https://www.idref.fr/Sru/Solr?q=persname_t:("Nom" AND "Prénom")&wt=json&fl=…&rows=N (testé le 2026-12-09) :
{"response": {"numFound", "docs": [{"ppn_z", "affcourt_z" (« Nom, Prénom (1930-2002 ; métier) »),
"bestnom_s": [...], "bestprenom_s": [...], "naissance_s": ["AAAAMMJJ"], "deces_s": [...], "recordtype_z"}]}}.
La notice est https://www.idref.fr/<ppn> ; ce même identifiant sert de clé sur theses.fr.

Fiabilité : nom exact seulement (app/core/names.name_match) ; chaque candidat reste « possible ».
"""
from __future__ import annotations

import re

import httpx

from app.core.http import PANDITE_UA, get_with_retry
from app.core.models import InputType, Query, Result
from app.core.names import EXACT, classify_keyword, name_match, score_candidate, split_name
from app.core.registry import module

NAME = "name_idref"
API = "https://www.idref.fr/Sru/Solr"
PLATFORM = "IdRef (notices d'autorité)"
HEADERS = {"Accept": "application/json", "User-Agent": PANDITE_UA}
FIELDS = "ppn_z,affcourt_z,bestnom_s,bestprenom_s,naissance_s,deces_s,recordtype_z"
ROWS = 30
# caractères sans rôle dans un nom : retirés pour ne rien injecter dans la requête Solr
UNSAFE = re.compile(r"[^\w\s'’-]")


def _term(value: str) -> str:
    return '"' + UNSAFE.sub(" ", value).strip() + '"'


def _year(values) -> str | None:
    value = values[0] if isinstance(values, list) and values else None
    return value[:4] if isinstance(value, str) and re.fullmatch(r"\d{4}\w*", value) else None


def extract(full_name: str, docs: list, kw: dict) -> list[dict]:
    out, seen = [], set()
    for doc in docs:
        if not isinstance(doc, dict) or not isinstance(doc.get("ppn_z"), str) or doc["ppn_z"] in seen:
            continue
        noms, prenoms = doc.get("bestnom_s") or [], doc.get("bestprenom_s") or []
        if not (isinstance(noms, list) and noms and isinstance(prenoms, list) and prenoms):
            continue
        if name_match(full_name, str(prenoms[0]), str(noms[0])) != EXACT:
            continue
        seen.add(doc["ppn_z"])
        born, died = _year(doc.get("naissance_s")), _year(doc.get("deces_s"))
        hit = None
        if kw.get("annee"):
            hit = str(kw["annee"]) in {born, died} if born or died else None
        score, criteria = score_candidate(EXACT, keyword_hit=hit)
        cand = {"ppn": doc["ppn_z"], "notice": doc.get("affcourt_z"), "naissance": born, "deces": died,
                "score": score, "criteria": criteria}
        out.append({k: v for k, v in cand.items() if v is not None})
    out.sort(key=lambda c: -c["score"])
    return out


@module(name=NAME, inputs={InputType.NAME}, timeout=20,
        description="Nom + prénom : notices d'autorité IdRef (auteurs, chercheurs, universitaires)")
async def run(query: Query, client: httpx.AsyncClient) -> list[Result]:
    base = dict(module=NAME, platform=PLATFORM, url="https://www.idref.fr/", domain="idref.fr", category="info")
    splits = split_name(query.value)[:2]
    if not splits:
        return [Result(**base, exists=None, error="prénom + nom requis pour IdRef")]
    q = " OR ".join(f"persname_t:({_term(surname)} AND {_term(given)})" for given, surname in splits)
    try:
        r = await get_with_retry(client, API, headers=HEADERS, timeout=12, follow_redirects=False,
                                 params={"q": q, "wt": "json", "fl": FIELDS, "rows": ROWS})
        body = r.json() if r.status_code == 200 else None
    except httpx.HTTPError as e:
        return [Result(**base, exists=None, error=f"IdRef : {type(e).__name__}")]
    except ValueError:
        body = None
    response = body.get("response") if isinstance(body, dict) else None
    if not isinstance(response, dict) or not isinstance(response.get("docs"), list):
        return [Result(**base, exists=None, error=f"IdRef : réponse inattendue (HTTP {r.status_code})")]
    candidates = extract(query.value, response["docs"], classify_keyword(query.keyword))
    if not candidates:
        return [Result(**base, exists=False, data={"kind": "name_candidate_summary", "candidates": 0})]
    return [Result(**{**base, "platform": f"IdRef : {c.get('notice') or c['ppn']}",
                      "url": f"https://www.idref.fr/{c['ppn']}"}, exists=True,
                   data={"kind": "name_candidate", "source": "IdRef", **c, "rang": i + 1, "candidats": len(candidates)},
                   confirmation="possible",
                   confirmation_reason="même nom dans les notices d'autorité IdRef : un homonyme reste possible")
            for i, c in enumerate(candidates)]

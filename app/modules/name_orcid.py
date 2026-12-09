"""Nom + prénom -> chercheurs inscrits sur ORCID (registre international d'identifiants de chercheurs).

Source : API publique ORCID v3.0, sans jeton. Documentation : https://info.orcid.org/documentation/api-tutorials/api-tutorial-searching-the-orcid-registry/
GET https://pub.orcid.org/v3.0/expanded-search/?q=given-names:"Prénom" AND family-name:"Nom"&rows=N
avec Accept: application/json (testé le 2026-12-09) : {"num-found", "expanded-result": [{"orcid-id",
"given-names", "family-names", "credit-name", "other-name": [...], "email": [...], "institution-name": [...]}]}
; aucun résultat -> {"expanded-result": null, "num-found": 0}.

Les emails rendus publics par le chercheur deviennent des pivots proposés (un homonyme reste possible).
Fiabilité : nom exact seulement (app/core/names.name_match) ; chaque candidat reste « possible ».
"""
from __future__ import annotations

import re

import httpx

from app.core.http import PANDITE_UA, get_with_retry
from app.core.models import InputType, Pivot, Query, Result
from app.core.names import EXACT, classify_keyword, name_match, normalize, score_candidate, split_name
from app.core.profile_text import extract_emails
from app.core.registry import module

NAME = "name_orcid"
API = "https://pub.orcid.org/v3.0/expanded-search/"
PLATFORM = "ORCID"
HEADERS = {"Accept": "application/json", "User-Agent": PANDITE_UA}
ROWS = 50
UNSAFE = re.compile(r"[^\w\s'’-]")
ORCID_ID = re.compile(r"\d{4}-\d{4}-\d{4}-\d{3}[\dX]")


def _term(value: str) -> str:
    return '"' + UNSAFE.sub(" ", value).strip() + '"'


def _strings(value) -> list[str]:
    return [v for v in value if isinstance(v, str) and v.strip()] if isinstance(value, list) else []


def extract(full_name: str, results: list, kw: dict) -> list[dict]:
    out = []
    for r in results:
        if not isinstance(r, dict) or not isinstance(r.get("orcid-id"), str) or not ORCID_ID.fullmatch(r["orcid-id"]):
            continue
        if name_match(full_name, str(r.get("given-names") or ""), str(r.get("family-names") or "")) != EXACT:
            continue
        institutions = _strings(r.get("institution-name"))
        hit = None
        place = kw.get("entreprise") or kw.get("commune")
        if place:
            c = re.compile(rf"\b{re.escape(normalize(place))}\b")
            hit = any(c.search(normalize(i)) for i in institutions) or None
        score, criteria = score_candidate(EXACT, keyword_hit=hit)
        emails = [e for raw in _strings(r.get("email")) for e in extract_emails(raw)]
        cand = {"orcid": r["orcid-id"], "prenoms": r.get("given-names"), "nom": r.get("family-names"),
                "nom_publie": r.get("credit-name"), "autres_noms": _strings(r.get("other-name")),
                "institutions": institutions, "emails": emails, "score": score, "criteria": criteria}
        out.append({k: v for k, v in cand.items() if v not in (None, "", [])})
    out.sort(key=lambda c: (-c["score"], -len(c.get("institutions", []))))
    return out


@module(name=NAME, inputs={InputType.NAME}, timeout=20, description="Nom + prénom : chercheurs inscrits sur ORCID")
async def run(query: Query, client: httpx.AsyncClient) -> list[Result]:
    base = dict(module=NAME, platform=PLATFORM, url="https://orcid.org/", domain="orcid.org", category="info")
    splits = split_name(query.value)[:2]
    if not splits:
        return [Result(**base, exists=None, error="prénom + nom requis pour ORCID")]
    q = " OR ".join(f"(given-names:{_term(given)} AND family-name:{_term(surname)})" for given, surname in splits)
    try:
        r = await get_with_retry(client, API, headers=HEADERS, timeout=12, follow_redirects=False,
                                 params={"q": q, "rows": ROWS})
        body = r.json() if r.status_code == 200 else None
    except httpx.HTTPError as e:
        return [Result(**base, exists=None, error=f"ORCID : {type(e).__name__}")]
    except ValueError:
        body = None
    if not isinstance(body, dict) or "expanded-result" not in body:
        return [Result(**base, exists=None, error=f"ORCID : réponse inattendue (HTTP {r.status_code})")]
    candidates = extract(query.value, body.get("expanded-result") or [], classify_keyword(query.keyword))
    if not candidates:
        return [Result(**base, exists=False, data={"kind": "name_candidate_summary", "candidates": 0})]
    out = []
    for i, c in enumerate(candidates):
        pivots = [Pivot(type=InputType.EMAIL, value=e, strong=False,
                        source=f"ORCID {c['orcid']} : email public (homonyme possible)") for e in c.get("emails", [])]
        out.append(Result(**{**base, "platform": f"ORCID : {c.get('prenoms', '')} {c.get('nom', '')}".strip(),
                             "url": f"https://orcid.org/{c['orcid']}"}, exists=True,
                          data={"kind": "name_candidate", "source": "ORCID", **c, "rang": i + 1,
                                "candidats": len(candidates)},
                          pivots=pivots, confirmation="possible",
                          confirmation_reason="même nom dans le registre ORCID : un homonyme reste possible"))
    return out

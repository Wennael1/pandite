"""Nom + prénom -> formes auteur du référentiel HAL (archive ouverte de la recherche française).

Source : API publique de HAL, sans clé. Documentation : https://api.archives-ouvertes.fr/docs/ref/?resource=author
GET https://api.archives-ouvertes.fr/ref/author/?q=fullName_t:"Prénom Nom"&wt=json&fl=…&rows=N
(testé le 2026-12-09) : {"response": {"numFound", "docs": [{"docid" (« <personne>-<forme> »), "firstName_s",
"lastName_s", "fullName_s", "valid_s" (PREFERRED / VALID / INCOMING), "idHal_s"?, "orcidId_s"?: [url],
"emailDomain_s"?: [domaines]}]}}. Plusieurs formes d'une même personne partagent le préfixe de docid.

Le domaine de l'adresse professionnelle (ex. une université) aide à départager des homonymes.
Fiabilité : nom exact seulement (app/core/names.name_match) ; chaque candidat reste « possible ».
"""
from __future__ import annotations

import re
from urllib.parse import quote

import httpx

from app.core.http import PANDITE_UA, get_with_retry
from app.core.models import InputType, Query, Result
from app.core.names import EXACT, name_match, split_name
from app.core.registry import module

NAME = "name_hal"
API = "https://api.archives-ouvertes.fr/ref/author/"
SEARCH = "https://hal.science/search/index/"
PLATFORM = "HAL (archive ouverte)"
HEADERS = {"Accept": "application/json", "User-Agent": PANDITE_UA}
FIELDS = "docid,firstName_s,lastName_s,fullName_s,valid_s,idHal_s,orcidId_s,emailDomain_s"
ROWS = 50
UNSAFE = re.compile(r"[^\w\s'’-]")
ORCID = re.compile(r"https://orcid\.org/(\d{4}-\d{4}-\d{4}-\d{3}[\dX])")


def _strings(value) -> list[str]:
    return [v for v in value if isinstance(v, str)] if isinstance(value, list) else []


def extract(full_name: str, docs: list) -> list[dict]:
    """Formes auteur -> une fiche par personne (préfixe de docid), nom exact seulement."""
    people: dict[str, dict] = {}
    for doc in docs:
        if not isinstance(doc, dict) or not isinstance(doc.get("docid"), str):
            continue
        if name_match(full_name, str(doc.get("firstName_s") or ""), str(doc.get("lastName_s") or "")) != EXACT:
            continue
        id_hal = doc.get("idHal_s") if isinstance(doc.get("idHal_s"), str) else None
        key = doc["docid"].split("-")[0]
        p = people.setdefault(key, {"nom": doc.get("fullName_s"), "id_hal": None, "orcid": [], "email_domains": [],
                                    "formes": 0, "valide": False})
        p["formes"] += 1
        p["id_hal"] = p["id_hal"] or id_hal
        p["valide"] = p["valide"] or doc.get("valid_s") in ("PREFERRED", "VALID")
        for url in _strings(doc.get("orcidId_s")):
            if (m := ORCID.fullmatch(url)) and m.group(1) not in p["orcid"]:
                p["orcid"].append(m.group(1))
        for domain in _strings(doc.get("emailDomain_s")):
            if domain.lower() not in p["email_domains"]:
                p["email_domains"].append(domain.lower())
    out = sorted(people.values(), key=lambda p: (not p["id_hal"], not p["valide"], -p["formes"]))
    return [{k: v for k, v in p.items() if v not in (None, [], False)} for p in out]


@module(name=NAME, inputs={InputType.NAME}, timeout=20,
        description="Nom + prénom : auteurs du référentiel HAL (recherche française)")
async def run(query: Query, client: httpx.AsyncClient) -> list[Result]:
    base = dict(module=NAME, platform=PLATFORM, url="https://hal.science/", domain="hal.science", category="info")
    if not split_name(query.value):
        return [Result(**base, exists=None, error="prénom + nom requis pour HAL")]
    phrase = UNSAFE.sub(" ", query.value).strip()
    try:
        r = await get_with_retry(client, API, headers=HEADERS, timeout=12, follow_redirects=False,
                                 params={"q": f'fullName_t:"{phrase}"', "wt": "json", "fl": FIELDS, "rows": ROWS})
        body = r.json() if r.status_code == 200 else None
    except httpx.HTTPError as e:
        return [Result(**base, exists=None, error=f"HAL : {type(e).__name__}")]
    except ValueError:
        body = None
    response = body.get("response") if isinstance(body, dict) else None
    if not isinstance(response, dict) or not isinstance(response.get("docs"), list):
        return [Result(**base, exists=None, error=f"HAL : réponse inattendue (HTTP {r.status_code})")]
    candidates = extract(query.value, response["docs"])
    if not candidates:
        return [Result(**base, exists=False, data={"kind": "name_candidate_summary", "candidates": 0})]
    out = []
    for i, c in enumerate(candidates):
        q = f"authIdHal_s:{c['id_hal']}" if c.get("id_hal") else f'authFullName_s:"{phrase}"'
        out.append(Result(**{**base, "platform": f"HAL : {c.get('nom') or phrase}" + (f" ({c['id_hal']})" if c.get("id_hal") else ""),
                             "url": f"{SEARCH}?q={quote(q)}"}, exists=True,
                          data={"kind": "name_candidate", "source": "HAL", **c, "rang": i + 1, "candidats": len(candidates)},
                          confirmation="possible",
                          confirmation_reason="même nom dans le référentiel auteurs de HAL : un homonyme reste possible"))
    return out

"""Nom + prénom -> personnes décédées en France depuis 1970 (fichier INSEE des décès, via matchID).

Source : API publique de deces.matchid.io (projet du ministère de l'Intérieur, données INSEE en licence
ouverte, sans clé). Documentation : https://deces.matchid.io/deces/api/v1/docs/
GET /deces/api/v1/search?firstName=…&lastName=…&fuzzy=false&size=N (testé le 2026-12-09) :
{"response": {"total": n, "persons": [{"id", "name": {"first": [...], "last"}, "sex",
  "birth": {"date": "AAAAMMJJ", "location": {"city": [...], "departmentCode", "country"}},
  "death": {"date", "age", "location": {...}}, "links": {"wikidata", "wikipedia"}?}]}}
fuzzy=false limite aux noms exacts ; sans lui, l'API renvoie aussi des noms approchants.

Usage : écarter un homonyme décédé, ou dater un décès. Fiabilité : nom exact seulement
(app/core/names.name_match), chaque candidat reste « possible » ; aucun pivot n'est relancé.
"""
from __future__ import annotations

import re

import httpx

from app.core.http import PANDITE_UA, get_with_retry
from app.core.models import InputType, Query, Result
from app.core.names import EXACT, classify_keyword, name_match, normalize, score_candidate, split_name
from app.core.registry import module

NAME = "name_deces"
API = "https://deces.matchid.io/deces/api/v1/search"
SITE = "https://deces.matchid.io/search"
PLATFORM = "Décès INSEE (matchID)"
HEADERS = {"Accept": "application/json", "User-Agent": PANDITE_UA}
SIZE = 50
MAX_SPLITS = 2  # « Jean Pierre Dupont » : (Jean Pierre, Dupont) puis (Jean, Pierre Dupont)


def _date(value) -> str | None:
    """« 19321129 » -> « 1932-11-29 » ; jour ou mois inconnus (00) gardés tels quels."""
    if isinstance(value, str) and re.fullmatch(r"\d{8}", value):
        return f"{value[:4]}-{value[4:6]}-{value[6:]}"
    return None


def _place(location) -> str | None:
    if not isinstance(location, dict):
        return None
    city = location.get("city")
    city = city[0] if isinstance(city, list) and city else city if isinstance(city, str) else None
    dept = location.get("departmentCode")
    country = location.get("country")
    parts = [city, f"({dept})" if isinstance(dept, str) and dept else None,
             country if isinstance(country, str) and country != "France" else None]
    return " ".join(p for p in parts if p) or None


def _keyword_hit(person: dict, kw: dict) -> bool | None:
    events = [person.get(k) if isinstance(person.get(k), dict) else {} for k in ("birth", "death")]
    locations = [e.get("location") if isinstance(e.get("location"), dict) else {} for e in events]
    if kw.get("departement"):
        return kw["departement"] in {loc.get("departmentCode") for loc in locations}
    if kw.get("commune"):
        cities = [c for loc in locations for c in (loc.get("city") if isinstance(loc.get("city"), list) else [])
                  if isinstance(c, str)]
        return normalize(kw["commune"]) in {normalize(c) for c in cities}
    if kw.get("annee"):
        return str(kw["annee"]) in {str(e.get("date") or "")[:4] for e in events}
    return None


def extract(full_name: str, persons: list, kw: dict) -> list[dict]:
    """Fiches matchID -> candidats au nom exact, triés par score décroissant."""
    out = []
    for p in persons:
        if not isinstance(p, dict) or not isinstance(p.get("name"), dict):
            continue
        first = p["name"].get("first")
        prenoms = ", ".join(f for f in first if isinstance(f, str)) if isinstance(first, list) else str(first or "")
        nom = p["name"].get("last") if isinstance(p["name"].get("last"), str) else ""
        if name_match(full_name, prenoms, nom) != EXACT:
            continue
        birth = p.get("birth") if isinstance(p.get("birth"), dict) else {}
        death = p.get("death") if isinstance(p.get("death"), dict) else {}
        links = p.get("links") if isinstance(p.get("links"), dict) else {}
        score, criteria = score_candidate(EXACT, keyword_hit=_keyword_hit(p, kw))
        cand = {"id": p.get("id"), "prenoms": prenoms, "nom": nom, "sexe": p.get("sex"),
                "naissance": _date(birth.get("date")), "lieu_naissance": _place(birth.get("location")),
                "deces": _date(death.get("date")), "lieu_deces": _place(death.get("location")),
                "age": death.get("age") if type(death.get("age")) is int else None,
                "wikipedia": links.get("wikipedia") if isinstance(links.get("wikipedia"), str) else None,
                "score": score, "criteria": criteria}
        out.append({k: v for k, v in cand.items() if v not in (None, "")})
    out.sort(key=lambda c: (-c["score"], c.get("deces") or ""))
    return out


@module(name=NAME, inputs={InputType.NAME}, timeout=25,
        description="Nom + prénom : fichier des personnes décédées (INSEE, via matchID)")
async def run(query: Query, client: httpx.AsyncClient) -> list[Result]:
    base = dict(module=NAME, platform=PLATFORM, url=SITE, domain="matchid.io", category="info")
    splits = split_name(query.value)[:MAX_SPLITS]
    if not splits:
        return [Result(**base, exists=None, error="prénom + nom requis pour le fichier des décès")]

    persons: dict[str, dict] = {}
    for given, surname in splits:
        try:
            r = await get_with_retry(client, API, headers=HEADERS, timeout=12, follow_redirects=False,
                                     params={"firstName": given, "lastName": surname, "fuzzy": "false", "size": SIZE})
            body = r.json() if r.status_code == 200 else None
        except httpx.HTTPError as e:
            return [Result(**base, exists=None, error=f"matchID : {type(e).__name__}")]
        except ValueError:
            body = None
        response = body.get("response") if isinstance(body, dict) else None
        if not isinstance(response, dict) or not isinstance(response.get("persons"), list):
            return [Result(**base, exists=None, error=f"matchID : réponse inattendue (HTTP {r.status_code})")]
        for p in response["persons"]:
            if isinstance(p, dict):
                persons.setdefault(str(p.get("id") or id(p)), p)

    candidates = extract(query.value, list(persons.values()), classify_keyword(query.keyword))
    if not candidates:
        return [Result(**base, exists=False, data={"kind": "name_candidate_summary", "candidates": 0})]
    out = []
    for i, c in enumerate(candidates):
        label = f"{c['prenoms'].split(',')[0]} {c['nom']}".strip()
        dates = " – ".join(d for d in (c.get("naissance", "?")[:4], c.get("deces", "?")[:4]))
        out.append(Result(
            **{**base, "platform": f"Décès INSEE : {label} ({dates})"}, exists=True,
            evidence_url=f"{API.rsplit('/', 1)[0]}/id/{c['id']}" if re.fullmatch(r"[A-Za-z0-9_-]{6,40}", str(c.get("id"))) else None,
            data={"kind": "name_candidate", "source": "INSEE (matchID)", **c, "rang": i + 1,
                  "candidats": len(candidates)},
            confirmation="possible",
            confirmation_reason="même nom dans le fichier des personnes décédées : un homonyme reste possible",
        ))
    return out

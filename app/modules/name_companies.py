"""Nom + prénom -> dirigeants d'entreprise (personnes physiques) au registre national, API publique sans clé.

Source : recherche-entreprises.api.gouv.fr (DINUM, données INSEE / RNE, licence ouverte). Paramètres
nom_personne / prenoms_personne / type_personne=dirigeant, et departement / code_postal / dates de naissance
quand le mot-clé en donne. La date de naissance publiée est réduite au mois et à l'année.

Fiabilité : seuls les dirigeants dont le nom correspond EXACTEMENT (app/core/names.name_match) sont gardés.
Un homonyme reste possible : chaque candidat est plafonné à « possible », aucun pivot n'est relancé.
Les candidats sont regroupés par personne (nom, prénoms, mois de naissance) et triés par score.
Au-delà de 10 personnes sans mot-clé, data.note signale des homonymes nombreux.
"""
from __future__ import annotations

import asyncio
from urllib.parse import quote, quote_plus

import httpx

from app.core import store
from app.core.http import get_with_retry
from app.core.models import InputType, Query, Result
from app.core.names import EXACT, classify_keyword, name_match, normalize, score_candidate, split_name
from app.core.registry import module

NAME = "name_companies"
API = "https://recherche-entreprises.api.gouv.fr/search"
GEO = "https://geo.api.gouv.fr/communes"
HEADERS = {"Accept": "application/json", "User-Agent": "pandite (recherche personnelle)"}
TTL = 24 * 3600
PER_PAGE = 25  # maximum accepté par l'API
MAX_PAGES = 2
MAX_SPLITS = 2
MANY = 10
PLATFORM = "Registre des entreprises"


def bodacc_link(full_name: str) -> str:
    return f"https://www.bodacc.fr/pages/annonces-commerciales/?q={quote_plus(chr(34) + full_name + chr(34))}"


def _birth(d: dict) -> str | None:
    """« 1968-02 » -> « 02/1968 » ; année seule si c'est tout ce qui est publié."""
    date = d.get("date_de_naissance") or ""
    if len(date) >= 7 and date[4] == "-":
        return f"{date[5:7]}/{date[:4]}"
    return str(d["annee_de_naissance"]) if d.get("annee_de_naissance") else None


def _commune_hit(siege: dict, commune: str) -> bool:
    """« LYON 3EME » correspond à « Lyon » ; « LYONS-LA-FORET » non."""
    lib = normalize(siege.get("libelle_commune"))
    c = normalize(commune)
    return bool(c) and (lib == c or lib.startswith(c + " "))


def extract(full_name: str, results: list[dict], kw: dict) -> list[dict]:
    """Réponses de l'API -> une fiche par personne au nom exact, triée par score décroissant."""
    persons: dict[tuple, dict] = {}
    seen: set[tuple] = set()
    ent_filter = normalize(kw.get("entreprise"))
    for company in results:
        siren = company.get("siren")
        nom_complet = company.get("nom_complet") or company.get("nom_raison_sociale") or "?"
        if ent_filter and ent_filter not in normalize(nom_complet):
            continue
        siege = company.get("siege") or {}
        for d in company.get("dirigeants") or []:
            if d.get("type_dirigeant") != "personne physique":
                continue
            if name_match(full_name, d.get("prenoms"), d.get("nom")) != EXACT:
                continue
            if kw.get("annee") and str(d.get("annee_de_naissance") or "") not in ("", str(kw["annee"])):
                continue
            key = (normalize(d.get("nom")), normalize(d.get("prenoms")), d.get("date_de_naissance") or d.get("annee_de_naissance"))
            if (key, siren) in seen:  # même personne citée deux fois (deux qualités) : une seule ligne
                continue
            seen.add((key, siren))
            p = persons.setdefault(key, {
                "nom": d.get("nom"), "prenoms": d.get("prenoms"), "naissance": _birth(d), "entreprises": [],
            })
            p["entreprises"].append({
                "nom": nom_complet, "siren": siren, "qualite": d.get("qualite"),
                "commune": siege.get("libelle_commune"), "code_postal": siege.get("code_postal"),
                "departement": siege.get("departement"),
                "etat": "fermée" if company.get("etat_administratif") == "C" else "active",
                "url": f"https://annuaire-entreprises.data.gouv.fr/entreprise/{siren}" if siren else None,
                "_commune_hit": bool(kw.get("commune")) and _commune_hit(siege, kw["commune"]),
            })
    out = []
    for p in persons.values():
        hit = None
        if kw.get("commune"):
            hit = any(e["_commune_hit"] for e in p["entreprises"]) or None
        elif kw.get("departement") or kw.get("code_postal") or kw.get("entreprise") or kw.get("annee"):
            hit = True  # déjà filtré par l'API ou ci-dessus
        for e in p["entreprises"]:
            e.pop("_commune_hit", None)
        p["score"], p["criteria"] = score_candidate(EXACT, keyword_hit=hit)
        out.append(p)
    out.sort(key=lambda p: (-p["score"], -len(p["entreprises"]), p["prenoms"] or ""))
    return out


async def _get_json(client: httpx.AsyncClient, url: str, params: dict) -> tuple[dict | list | None, str | None]:
    """(données, erreur) avec cache 24 h ; une erreur n'est jamais mise en cache."""
    key = url + "?" + "&".join(f"{k}={v}" for k, v in sorted(params.items()))
    cached = await store.cache_get(NAME, key)
    if cached is not None:
        return cached, None
    try:
        r = await get_with_retry(client, url, timeout=8, params=params, headers=HEADERS)
    except httpx.HTTPError as e:
        return None, f"{type(e).__name__}"
    if r.status_code == 429:
        return None, "HTTP 429 (rate limit)"
    if r.status_code != 200:
        return None, f"HTTP {r.status_code}"
    try:
        data = r.json()
    except ValueError:
        return None, "réponse non JSON"
    await store.cache_set(NAME, key, data, TTL)
    return data, None


async def resolve_commune(client: httpx.AsyncClient, kw: dict) -> dict:
    """Vérifie qu'un mot-clé lu comme ville est bien une commune (geo.api.gouv.fr) et en tire le département.

    Aucune commune de ce nom : le mot-clé devient un filtre sur le nom de l'entreprise.
    """
    if not kw.get("commune"):
        return kw
    data, err = await _get_json(client, GEO, {"nom": kw["commune"], "fields": "nom,code,codeDepartement",
                                              "boost": "population", "limit": "5"})
    if err:  # API Géo injoignable : on garde la ville sans filtre de département
        return kw
    exact = [c for c in (data or []) if normalize(c.get("nom")) == normalize(kw["commune"])]
    kw = dict(kw)
    if exact:
        kw["departement"] = kw.get("departement") or exact[0].get("codeDepartement")
        kw["commune"] = exact[0].get("nom")
    else:
        kw["entreprise"], kw["commune"], kw["kind"] = kw["commune"], None, "entreprise"
    return kw


async def _search(client: httpx.AsyncClient, prenoms: str, nom: str, kw: dict) -> tuple[list[dict], str | None]:
    params = {"nom_personne": nom, "prenoms_personne": prenoms, "type_personne": "dirigeant",
              "per_page": str(PER_PAGE)}
    if kw.get("code_postal"):
        params["code_postal"] = kw["code_postal"]
    elif kw.get("departement"):
        params["departement"] = kw["departement"]
    if kw.get("annee"):
        params["date_naissance_personne_min"] = f"{kw['annee']}-01-01"
        params["date_naissance_personne_max"] = f"{kw['annee']}-12-31"
    results: list[dict] = []
    for page in range(1, MAX_PAGES + 1):
        data, err = await _get_json(client, API, {**params, "page": str(page)})
        if err:
            return results, err
        results += data.get("results") or []
        if page >= (data.get("total_pages") or 0):
            break
    return results, None


@module(name=NAME, inputs={InputType.NAME}, timeout=20,
        description="Nom + prénom : dirigeants d'entreprise au nom exact (API Recherche d'entreprises), lien BODACC")
async def run(query: Query, client: httpx.AsyncClient) -> list[Result]:
    full = query.value
    kw = await resolve_commune(client, classify_keyword(query.keyword))
    splits = split_name(full)[:MAX_SPLITS]
    link = Result(module=NAME, platform="BODACC : annonces légales", exists=None, url=bodacc_link(full),
                  domain="bodacc.fr", category="link", data={"kind": "search_link", "category": "Annuaires"})
    search_url = f"https://annuaire-entreprises.data.gouv.fr/rechercher?terme={quote(full)}"
    if not splits:  # un seul mot : aucune recherche possible, ce n'est pas « aucun dirigeant »
        return [Result(module=NAME, platform=PLATFORM, exists=None, url=search_url, domain="data.gouv.fr",
                       category="info", error="prénom + nom requis pour le registre des entreprises"), link]
    answers = await asyncio.gather(*(_search(client, p, n, kw) for p, n in splits))
    companies = [c for res, _ in answers for c in res]
    errors = [e for _, e in answers if e]
    candidates = extract(full, companies, kw)

    if errors and not companies:
        return [Result(module=NAME, platform=PLATFORM, exists=None, url=search_url, domain="data.gouv.fr",
                       category="info", error=errors[0]), link]
    filters = {k: kw[k] for k in ("commune", "departement", "code_postal", "annee", "entreprise") if kw.get(k)}
    note = None
    if len(candidates) > MANY and not query.keyword:
        note = (f"homonymes nombreux : {len(candidates)} dirigeants portent ce nom ; "
                "ajoutez une ville, un département ou une année après une virgule")
    if not candidates:
        return [Result(module=NAME, platform=PLATFORM, exists=False, url=search_url, domain="data.gouv.fr",
                       category="info", data={"kind": "name_candidate_summary", "candidates": 0, "filters": filters}),
                link]
    out = []
    for i, p in enumerate(candidates):
        first = p["entreprises"][0]
        data = {"kind": "name_candidate", "source": PLATFORM, **p, "entreprise": first["nom"],
                "siren": first["siren"], "qualite": first["qualite"], "commune": first["commune"],
                "rang": i + 1, "candidats": len(candidates), "filters": filters}
        if note:
            data["note"] = note
        out.append(Result(
            module=NAME, platform=f"{PLATFORM} : {p['prenoms']} {p['nom']}".strip(), exists=True,
            url=first["url"] or search_url, domain="data.gouv.fr", category="info", data=data,
            confirmation="possible",
            confirmation_reason="même nom au registre des entreprises : un homonyme reste possible",
        ))
    return out + [link]

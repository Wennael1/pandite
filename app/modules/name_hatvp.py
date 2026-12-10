"""Nom + prénom -> déclarations d'intérêts et de patrimoine publiées par la HATVP (responsables publics).

Source : liste open data de la Haute Autorité pour la transparence de la vie publique
(https://www.hatvp.fr/livraison/opendata/liste.csv, licence ouverte, sans clé, ~3,4 Mo, ~14 000 lignes,
mise à jour régulière). Colonnes (testé le 2026-12-09) : civilite;prenom;nom;classement;type_mandat;qualite;
type_document;departement;date_publication;date_depot;nom_fichier;url_dossier;open_data;statut_publication;
id_origine;url_photo. Séparateur « ; », UTF-8, pas de guillemets.

Une ligne = un document (di, dia, dim, dsp…) pour un mandat. Les lignes sont regroupées par déclarant
(url_dossier, qui redirige vers la fiche nominative) ; le PDF publié est servi sous /livraison/dossiers/.

Seuls les responsables publics (élus, membres du gouvernement, hauts fonctionnaires…) figurent dans cette
liste. Fiabilité : nom exact seulement (app/core/names.name_match) ; un homonyme reste possible, chaque
candidat est donc « possible » et aucun pivot n'est relancé. Le fichier est gardé 24 h en mémoire.
"""
from __future__ import annotations

import asyncio
import csv
import io
import re
import time

import httpx

from app.core.http import PANDITE_UA, get_with_retry
from app.core.models import InputType, Query, Result
from app.core.names import EXACT, classify_keyword, name_match, normalize, score_candidate, split_name
from app.core.registry import module

NAME = "name_hatvp"
BASE = "https://www.hatvp.fr"
CSV_URL = f"{BASE}/livraison/opendata/liste.csv"
SEARCH_URL = f"{BASE}/consulter-les-declarations/"
HEADERS = {"User-Agent": PANDITE_UA}
TTL = 24 * 3600
PLATFORM = "HATVP : déclarations publiques"
KEEP = ("prenom", "nom", "type_mandat", "qualite", "type_document", "departement", "date_publication",
        "date_depot", "nom_fichier", "url_dossier", "statut_publication")
DOC_TYPES = {
    "di": "déclaration d'intérêts", "dim": "déclaration d'intérêts modificative",
    "dia": "déclaration d'intérêts et d'activités", "diam": "déclaration d'intérêts et d'activités modificative",
    "dsp": "déclaration de situation patrimoniale", "dspm": "déclaration de situation patrimoniale modificative",
    "dspfm": "déclaration de situation patrimoniale de fin de mandat",
}

_cache: dict = {"at": 0.0, "rows": None}
_lock = asyncio.Lock()


def parse_csv(text: str) -> list[dict]:
    """Texte du CSV -> lignes réduites aux colonnes utiles. Une ligne sans nom est ignorée."""
    reader = csv.DictReader(io.StringIO(text.lstrip("﻿")), delimiter=";")
    if not reader.fieldnames or "nom" not in reader.fieldnames or "prenom" not in reader.fieldnames:
        raise ValueError("format du fichier HATVP inattendu")
    return [{k: (row.get(k) or "").strip() for k in KEEP} for row in reader if (row.get("nom") or "").strip()]


async def load_rows(client: httpx.AsyncClient) -> tuple[list[dict] | None, str | None]:
    """(lignes, erreur) ; le fichier est gardé TTL secondes en mémoire, une erreur n'est jamais gardée."""
    async with _lock:
        if _cache["rows"] is not None and time.time() - _cache["at"] < TTL:
            return _cache["rows"], None
        try:
            r = await get_with_retry(client, CSV_URL, timeout=20, headers=HEADERS)
        except httpx.HTTPError as e:
            return None, type(e).__name__
        if r.status_code == 429:
            return None, "HTTP 429 (rate limit)"
        if r.status_code != 200:
            return None, f"HTTP {r.status_code}"
        try:
            rows = parse_csv(r.content.decode("utf-8", errors="replace"))
        except (ValueError, csv.Error) as e:
            return None, str(e)
        _cache.update(at=time.time(), rows=rows)
        return rows, None


def _doc(row: dict) -> dict:
    t = row["type_document"]
    return {
        "type": DOC_TYPES.get(t, t), "mandat": row["qualite"] or None, "depot": row["date_depot"] or None,
        "publication": row["date_publication"] or None, "statut": row["statut_publication"] or None,
        "pdf": f"{BASE}/livraison/dossiers/{row['nom_fichier']}" if row["nom_fichier"] else None,
    }


def extract(full_name: str, rows: list[dict], kw: dict) -> list[dict]:
    """Lignes -> une fiche par déclarant au nom exact, triée par score décroissant."""
    people: dict[str, dict] = {}
    for row in rows:
        if name_match(full_name, row["prenom"], row["nom"]) != EXACT:
            continue
        key = row["url_dossier"] or f"{normalize(row['nom'])}|{normalize(row['prenom'])}"
        p = people.setdefault(key, {"nom": row["nom"], "prenoms": row["prenom"], "mandats": [], "departements": [],
                                    "declarations": [], "url_dossier": row["url_dossier"]})
        if row["qualite"] and row["qualite"] not in p["mandats"]:
            p["mandats"].append(row["qualite"])
        if row["departement"] and row["departement"] not in p["departements"]:
            p["departements"].append(row["departement"])
        p["declarations"].append(_doc(row))
    out = []
    for p in people.values():
        hit = None
        if kw.get("departement"):
            hit = kw["departement"] in p["departements"] if p["departements"] else None
        elif kw.get("commune"):
            c = re.compile(rf"\b{re.escape(normalize(kw['commune']))}\b")
            hit = any(c.search(normalize(m)) for m in p["mandats"]) or None
        p["score"], p["criteria"] = score_candidate(EXACT, keyword_hit=hit)
        p["declarations"].sort(key=lambda d: d["depot"] or "", reverse=True)
        out.append(p)
    out.sort(key=lambda p: (-p["score"], -len(p["declarations"]), p["prenoms"]))
    return out


@module(name=NAME, inputs={InputType.NAME}, timeout=30,
        description="Nom + prénom : déclarations d'intérêts / de patrimoine publiées par la HATVP (responsables publics)")
async def run(query: Query, client: httpx.AsyncClient) -> list[Result]:
    full = query.value
    if not split_name(full):
        return [Result(module=NAME, platform=PLATFORM, exists=None, url=SEARCH_URL, domain="hatvp.fr",
                       category="info", error="prénom + nom requis pour la HATVP")]
    rows, err = await load_rows(client)
    if err:
        return [Result(module=NAME, platform=PLATFORM, exists=None, url=SEARCH_URL, domain="hatvp.fr",
                       category="info", error=err)]
    candidates = extract(full, rows, classify_keyword(query.keyword))
    if not candidates:
        return [Result(module=NAME, platform=PLATFORM, exists=False, url=SEARCH_URL, domain="hatvp.fr",
                       category="info", data={"kind": "name_candidate_summary", "candidates": 0})]
    out = []
    for i, p in enumerate(candidates):
        url = f"{BASE}{p.pop('url_dossier')}" if p.get("url_dossier") else SEARCH_URL
        data = {"kind": "name_candidate", "source": "HATVP", **p, "rang": i + 1, "candidats": len(candidates)}
        out.append(Result(
            module=NAME, platform=f"HATVP : {p['prenoms']} {p['nom']}".strip(), exists=True, url=url,
            domain="hatvp.fr", category="info", data=data, confirmation="possible",
            confirmation_reason="même nom dans la liste des déclarants HATVP : un homonyme reste possible",
        ))
    return out

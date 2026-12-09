"""Nom + prénom -> personnes décrites dans Wikidata (personnalités publiques), comptes déclarés en pivots.

Source : API MediaWiki de Wikidata, sans clé (testé le 2026-12-09) :
1. GET https://www.wikidata.org/w/api.php?action=query&list=search&srsearch="Prénom Nom" haswbstatement:P31=Q5
   &format=json&srprop= -> {"query": {"search": [{"title": "Q…"}]}} (humains seulement, recherche approchante) ;
2. GET …?action=wbgetentities&ids=Q1|Q2&props=labels|descriptions|aliases|claims&languages=fr|en&format=json
   -> {"entities": {"Q…": {"labels", "descriptions", "aliases", "claims": {"P569": [{"mainsnak":
   {"datavalue": {"value": {"time": "+1969-12-28T00:00:00Z"}}}}], "P2037": [… "value": "pseudo"], …}}}}.

Politique User-Agent de Wikimedia (https://meta.wikimedia.org/wiki/User-Agent_policy) : sans adresse de
contact, les requêtes de ce client sont refusées (403 « Please respect our robot policy »). L'opérateur
renseigne PANDITE_CONTACT (URL ou email) ; sans lui, le module ne tourne pas.

Fiabilité : libellé ou alias identique au nom cherché ; chaque candidat reste « possible ». Les comptes
déclarés (GitHub, X, Instagram, Mastodon, TikTok, YouTube) sont des pivots proposés, jamais relancés seuls.
"""
from __future__ import annotations

import os
import re

import httpx

from app.core.http import PANDITE_UA, get_with_retry
from app.core.models import InputType, Pivot, Query, Result
from app.core.names import normalize, split_name
from app.core.registry import module

NAME = "name_wikidata"
API = "https://www.wikidata.org/w/api.php"
PLATFORM = "Wikidata"
MAX_ENTITIES = 10
UNSAFE = re.compile(r"[^\w\s'’-]")
QID = re.compile(r"Q[1-9]\d{0,11}")
# propriété -> (domaine, nom) ; la valeur est le pseudo (Mastodon : pseudo@instance)
ACCOUNTS = {"P2037": ("github.com", "GitHub"), "P2002": ("x.com", "X"), "P2003": ("instagram.com", "Instagram"),
            "P7085": ("tiktok.com", "TikTok"), "P11245": ("youtube.com", "YouTube"), "P4033": (None, "Mastodon")}
HANDLE = re.compile(r"@?([A-Za-z0-9_.-]{2,40})")


def headers() -> dict | None:
    contact = os.getenv("PANDITE_CONTACT", "").strip()
    if not contact or any(c in contact for c in "\r\n()"):
        return None
    return {"Accept": "application/json", "User-Agent": f"{PANDITE_UA} (+{contact})"}


def _values(claims: dict, prop: str) -> list:
    out = []
    for claim in claims.get(prop) or []:
        value = ((claim.get("mainsnak") or {}).get("datavalue") or {}).get("value") if isinstance(claim, dict) else None
        if value is not None:
            out.append(value)
    return out


def _year(claims: dict, prop: str) -> str | None:
    for value in _values(claims, prop):
        if isinstance(value, dict) and isinstance(value.get("time"), str):
            match = re.match(r"[+-](\d{4})", value["time"])
            if match:
                return match.group(1)
    return None


def _text(entity: dict, key: str) -> str | None:
    values = entity.get(key) or {}
    for lang in ("fr", "en"):
        if isinstance(values.get(lang), dict) and isinstance(values[lang].get("value"), str):
            return values[lang]["value"]
    return None


def account_pivots(claims: dict, label: str) -> tuple[dict, list[Pivot]]:
    accounts, pivots = {}, []
    for prop, (domain, name) in ACCOUNTS.items():
        for value in _values(claims, prop):
            if not isinstance(value, str):
                continue
            handle, host = (value.lstrip("@").split("@", 1) + [None])[:2] if prop == "P4033" else (value, domain)
            match = HANDLE.fullmatch(handle or "")
            if not match or not host:
                continue
            accounts.setdefault(name, []).append(value)
            pivots.append(Pivot(type=InputType.USERNAME, value=match.group(1), strong=False, domain=host.lower(),
                                source=f"Wikidata : compte {name} de « {label} » (homonyme possible)"))
    return accounts, pivots


def extract(full_name: str, entities: dict, order: list[str]) -> list[dict]:
    wanted = normalize(full_name)
    out = []
    for qid in order:
        entity = entities.get(qid)
        if not isinstance(entity, dict) or not isinstance(entity.get("claims"), dict):
            continue
        names = [v.get("value") for v in (entity.get("labels") or {}).values() if isinstance(v, dict)]
        names += [a.get("value") for aliases in (entity.get("aliases") or {}).values() if isinstance(aliases, list)
                  for a in aliases if isinstance(a, dict)]
        if wanted not in {normalize(n) for n in names if isinstance(n, str)}:
            continue
        label = _text(entity, "labels") or full_name
        accounts, pivots = account_pivots(entity["claims"], label)
        cand = {"qid": qid, "label": label, "description": _text(entity, "descriptions"),
                "naissance": _year(entity["claims"], "P569"), "deces": _year(entity["claims"], "P570"),
                "comptes": accounts or None, "_pivots": pivots}
        out.append({k: v for k, v in cand.items() if v is not None})
    return out


@module(name=NAME, inputs={InputType.NAME}, timeout=20,
        description="Nom + prénom : personnalités décrites dans Wikidata (comptes déclarés en pivots proposés)")
async def run(query: Query, client: httpx.AsyncClient) -> list[Result]:
    base = dict(module=NAME, platform=PLATFORM, url="https://www.wikidata.org/", domain="wikidata.org", category="info")
    if not split_name(query.value):
        return [Result(**base, exists=None, error="prénom + nom requis pour Wikidata")]
    hdrs = headers()
    if hdrs is None:
        return [Result(**base, exists=None, data={"action": "contact_required"},
                       error="contact requis : renseignez PANDITE_CONTACT (politique User-Agent de Wikimedia)")]
    phrase = UNSAFE.sub(" ", query.value).strip()
    try:
        r = await get_with_retry(client, API, headers=hdrs, timeout=12, follow_redirects=False, params={
            "action": "query", "list": "search", "srsearch": f'"{phrase}" haswbstatement:P31=Q5',
            "srlimit": MAX_ENTITIES, "srprop": "", "format": "json"})
        body = r.json() if r.status_code == 200 else None
        hits = (body.get("query") or {}).get("search") if isinstance(body, dict) else None
        if not isinstance(hits, list):
            return [Result(**base, exists=None, error=f"Wikidata : réponse inattendue (HTTP {r.status_code})")]
        order = [h["title"] for h in hits if isinstance(h, dict) and QID.fullmatch(str(h.get("title")))]
        if not order:
            return [Result(**base, exists=False, data={"kind": "name_candidate_summary", "candidates": 0})]
        r = await get_with_retry(client, API, headers=hdrs, timeout=12, follow_redirects=False, params={
            "action": "wbgetentities", "ids": "|".join(order), "props": "labels|descriptions|aliases|claims",
            "languages": "fr|en", "format": "json"})
        body = r.json() if r.status_code == 200 else None
    except httpx.HTTPError as e:
        return [Result(**base, exists=None, error=f"Wikidata : {type(e).__name__}")]
    except ValueError:
        body = None
    if not isinstance(body, dict) or not isinstance(body.get("entities"), dict):
        return [Result(**base, exists=None, error=f"Wikidata : réponse inattendue (HTTP {r.status_code})")]
    candidates = extract(query.value, body["entities"], order)
    if not candidates:
        return [Result(**base, exists=False, data={"kind": "name_candidate_summary", "candidates": 0})]
    out = []
    for i, c in enumerate(candidates):
        pivots = c.pop("_pivots")
        dates = f" ({c.get('naissance', '?')} – {c['deces']})" if c.get("deces") else (
            f" (né·e en {c['naissance']})" if c.get("naissance") else "")
        out.append(Result(**{**base, "platform": f"Wikidata : {c['label']}{dates}",
                             "url": f"https://www.wikidata.org/wiki/{c['qid']}"}, exists=True,
                          data={"kind": "name_candidate", "source": "Wikidata", **c, "rang": i + 1,
                                "candidats": len(candidates)},
                          pivots=pivots, confirmation="possible",
                          confirmation_reason="même nom qu'une personne décrite dans Wikidata : un homonyme reste possible"))
    return out

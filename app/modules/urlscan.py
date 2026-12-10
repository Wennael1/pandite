"""Domaine / IP -> analyses urlscan.io DÉJÀ publiées par d'autres (recherche seule).

JAMAIS de soumission (/api/v1/scan) : lancer une analyse ferait visiter le site par urlscan et la rendrait
publique. On lit seulement l'index de recherche :
  GET https://urlscan.io/api/v1/search/?q=page.domain:"<domaine>"  (ou page.ip:"<IP>")
Réponse : results[] (task : date, URL soumise, tags ; page : URL finale, titre, IP, ASN, serveur, pays,
émetteur TLS, âge du domaine), total, has_more, search_date_limit_days (30 jours sans clé, observé).
« page.domain » plutôt que « domain » : « domain:example.com » renvoie aussi les pages qui ont seulement
chargé une ressource du domaine (newsweekjapan.jp pour example.com, observé le 2026-12-09).
Limite sans clé : 30 recherches / minute par IP (en-têtes x-rate-limit-*).
"""
from __future__ import annotations

import ipaddress

import httpx

from app.core import store
from app.core.http import PANDITE_UA, get_with_retry
from app.core.models import InputType, Query, Result
from app.core.registry import module

SEARCH = "https://urlscan.io/api/v1/search/"
HEADERS = {"Accept": "application/json", "User-Agent": PANDITE_UA}
SIZE = 20
MAX_LIST = 10
TTL = 12 * 3600


def search_query(query: Query) -> str:
    field = "page.ip" if query.type is InputType.IP else "page.domain"
    return f'{field}:"{query.value}"'


def summarize(results: list[dict]) -> list[str]:
    """« 2026-12-09 · https://example.com/ · Example Domain · 172.66.147.243 AS13335 · tags phishing »."""
    out = []
    for x in results[:MAX_LIST]:
        task, page = x.get("task") or {}, x.get("page") or {}
        parts = [(task.get("time") or "")[:10], page.get("url") or task.get("url") or "?"]
        if page.get("title"):
            parts.append(page["title"][:80])
        if page.get("ip"):
            parts.append(f"{page['ip']} {page.get('asn') or ''}".strip())
        if task.get("tags"):
            parts.append("tags " + ", ".join(task["tags"][:5]))
        out.append(" · ".join(parts))
    return out


def parse(d: dict, query: Query) -> dict:
    results = d.get("results") or []
    data: dict = {"analyses": d.get("total", len(results))}
    if d.get("has_more"):
        data["analyses"] = f"{data['analyses']}+"
    if d.get("search_date_limit_days"):
        data["periode_couverte"] = f"{d['search_date_limit_days']} derniers jours (recherche sans clé)"
    data["dernieres"] = summarize(results)
    data["liens"] = [f"https://urlscan.io/result/{x['_id']}/" for x in results[:MAX_LIST] if x.get("_id")]
    if query.type is InputType.DOMAIN:
        ips = [(x.get("page") or {}).get("ip") for x in results]
        data["ip_vues"] = sorted({ip for ip in ips if ip})
        servers = [(x.get("page") or {}).get("server") for x in results]
        data["serveurs_vus"] = sorted({s for s in servers if s})
    else:
        data["domaines_vus"] = sorted({(x.get("page") or {}).get("domain") for x in results} - {None})
    tags = sorted({t for x in results for t in (x.get("task") or {}).get("tags") or []})
    if tags:
        data["tags"] = tags  # « phishing », « malicious »… posés par les auteurs des analyses
    return data


@module(name="urlscan", inputs={InputType.DOMAIN, InputType.IP}, timeout=25,
        description="Analyses urlscan.io déjà publiques du domaine ou de l'IP (recherche seule, jamais de scan)")
async def run(query: Query, client: httpx.AsyncClient) -> list[Result]:
    q = search_query(query)
    base = dict(module="urlscan", platform=f"urlscan {query.value}", domain="urlscan.io", category="info",
                url=f"{SEARCH}?{httpx.QueryParams({'q': q})}")  # chaque analyse a aussi son lien (data.liens)
    if query.type is InputType.IP and not ipaddress.ip_address(query.value).is_global:
        return [Result(**base, exists=None, error="adresse privée ou réservée : rien d'indexé")]
    d = await store.cache_get("urlscan", q)
    if d is None:
        try:
            r = await get_with_retry(client, SEARCH, params={"q": q, "size": SIZE}, timeout=20, headers=HEADERS)
        except httpx.HTTPError as e:
            return [Result(**base, exists=None, error=f"urlscan injoignable ({type(e).__name__})")]
        if r.status_code == 429:
            return [Result(**base, exists=None, error="urlscan : quota dépassé (HTTP 429)")]
        try:
            d = r.json()
        except ValueError:
            return [Result(**base, exists=None, error=f"urlscan : HTTP {r.status_code}, réponse non JSON")]
        if r.status_code != 200:
            return [Result(**base, exists=None, error=f"urlscan : HTTP {r.status_code} ({d.get('message') or ''})")]
        await store.cache_set("urlscan", q, d, TTL)
    data = parse(d, query)
    return [Result(**base, exists=bool(d.get("results")), data=data)]

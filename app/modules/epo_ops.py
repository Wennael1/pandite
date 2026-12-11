"""Candidats issus des seules données bibliographiques publiques d’OPS."""
from __future__ import annotations

import re
from xml.etree import ElementTree as ET

import httpx

from app.core.company import info, norm, resolve
from app.core.models import InputType, Query, Result
from app.core.registry import module
from app.modules._personal_sources import access_token, consult, key_required, personal_key

# vérifié sur la documentation du 2026-12-11 et par curl sans clé (401/403)
# https://link.epo.org/web/web-services/ops/en-ops-v3.2-documentation-version-1.3.21.pdf
MODULE = "epo_ops"
PLATFORM = "OEB Open Patent Services"
TOKEN = "https://ops.epo.org/3.2/auth/accesstoken"
API = "https://ops.epo.org/3.2/rest-services/published-data/search/biblio"
WEB = "https://worldwide.espacenet.com/"
NS = {"ops": "http://ops.epo.org", "doc": "http://www.epo.org/exchange"}
LIMIT = 25


def _parse(content: bytes, words: set[str]) -> dict:
    try:
        search = ET.fromstring(content).find("ops:biblio-search", NS)
    except ET.ParseError as exc:
        raise ValueError("XML invalide") from exc
    if search is None:
        raise ValueError("résultats bibliographiques absents")
    documents = search.findall("ops:search-result/doc:exchange-documents/doc:exchange-document", NS)
    candidates = {}
    for document in documents:
        biblio = document.find("doc:bibliographic-data", NS)
        if biblio is None:
            continue
        publication = "".join(document.get(k, "") for k in ("country", "doc-number", "kind"))
        if not re.fullmatch(r"[A-Z]{2}[0-9A-Z]+", publication):
            continue
        parties = {}
        for role, label in (("applicant", "demandeurs"), ("inventor", "inventeurs")):
            path = f"doc:parties/doc:{role}s/doc:{role}/doc:{role}-name/doc:name"
            matches = [n.text for n in biblio.findall(path, NS)
                       if words <= set(norm(re.sub(r"\s*\[[A-Z]{2}\]$", "", n.text or "")).split())]
            if matches:
                parties[label] = list(dict.fromkeys(matches))
        if not parties:
            continue
        date = biblio.findtext("doc:publication-reference/doc:document-id/doc:date", namespaces=NS)
        candidates[publication] = {
            "publication": publication, "date de publication": date, **parties,
            "titre": biblio.findtext("doc:invention-title", namespaces=NS),
            "fiche Espacenet": str(httpx.URL(f"{WEB}patent/search", params={"q": f"pn={publication}"})),
        }
    total = int(search.attrib["total-result-count"])
    return {"candidats à vérifier (homonymes possibles)": list(candidates.values()),
            "total OPS avant filtrage": total, "extrait": total > len(documents)}


@module(name=MODULE, inputs={InputType.NAME, InputType.COMPANY}, timeout=26, account=MODULE,
        description="OEB OPS : publications de brevets par nom de demandeur ou d’inventeur")
async def run(query: Query, client: httpx.AsyncClient) -> list[Result]:
    result = info(MODULE, PLATFORM, None, WEB, "epo.org")
    key = personal_key(MODULE)
    if not key:
        return [key_required(result, MODULE)]

    name = query.value
    if query.type is InputType.COMPANY and query.siren:
        target = await resolve(client, query)
        if not target.name:
            result.error = target.error or "dénomination de l’entreprise introuvable"
            return [result]
        name = target.name
    # Une chaîne de mots neutralise les guillemets, métacaractères et opérateurs CQL saisis.
    term = " ".join(re.findall(r"[^\W_]+", name))
    words = set(norm(term).split())
    if not words or (query.type is InputType.NAME and len(name.split()) < 2):
        result.error = "prénom et nom requis" if query.type is InputType.NAME else "dénomination requise"
        result.status_detail = "not_applicable"
        return [result]

    url = str(httpx.URL(API, params={"q": f'ia all "{term}"'}))
    result.evidence_url = url

    async def fetch() -> dict | None:
        token = await access_token(client, TOKEN, key, basic=True)
        response = await client.get(url, headers={"Authorization": f"Bearer {token}", "Accept": "application/exchange+xml",
                                                  "X-OPS-Range": f"1-{LIMIT}"},
                                    follow_redirects=False, timeout=8)
        if response.status_code == 404 and b"SERVER.EntityNotFound" in response.content:
            return {"total OPS avant filtrage": 0}
        response.raise_for_status()
        return _parse(response.content, words)

    return [await consult(result, MODULE, key, url, 5, 60, fetch)]

"""Registre ORCID simulé, puis l'API publique."""
import asyncio

import httpx
import pytest

from app.core.inputs import parse_input
from app.core.models import InputType
from app.modules import name_orcid


def search(raw, handler=None):
    async def go():
        transport = httpx.MockTransport(handler) if handler else None
        async with httpx.AsyncClient(transport=transport) as client:
            return await name_orcid.run(parse_input(raw, InputType.NAME), client)
    return asyncio.run(go())


RESULTS = [
    {"orcid-id": "0000-0000-0000-0001", "given-names": "Zorbak", "family-names": "Quilmendre", "credit-name": None,
     "other-name": [], "email": [], "institution-name": ["Université de Lyon"]},
    {"orcid-id": "0000-0000-0000-0002", "given-names": "Zorbak", "family-names": "Quilmendre",
     "credit-name": "Z. Quilmendre", "other-name": ["Z. Q."], "email": ["compte.fictif@example.org"],
     "institution-name": ["Université de Rennes"]},
    {"orcid-id": "0000-0000-0000-0003", "given-names": "Paul", "family-names": "Quilmendre"},
    {"orcid-id": "pas-un-id", "given-names": "Zorbak", "family-names": "Quilmendre"},
]


def test_candidates_keyword_and_email_pivot():
    def handler(request):
        assert request.url.host == "pub.orcid.org" and request.headers["accept"] == "application/json"
        assert request.url.params["q"] == '(given-names:"Zorbak" AND family-name:"Quilmendre")'
        return httpx.Response(200, json={"num-found": 4, "expanded-result": RESULTS})

    results = search("Zorbak Quilmendre, Rennes", handler)
    assert [r.data["orcid"] for r in results] == ["0000-0000-0000-0002", "0000-0000-0000-0001"]
    first = results[0]
    assert first.url == "https://orcid.org/0000-0000-0000-0002" and "mot-clé" in first.data["criteria"]
    assert [(p.type, p.value, p.strong) for p in first.pivots] == [(InputType.EMAIL, "compte.fictif@example.org", False)]
    assert results[1].pivots == []


@pytest.mark.parametrize("response,exists", [
    (httpx.Response(200, json={"expanded-result": None, "num-found": 0}), False),
    (httpx.Response(503), None),
    (httpx.Response(200, text="<html>"), None),
])
def test_tri_state(response, exists):
    assert search("Zorbak Quilmendre", lambda _: response)[0].exists is exists


@pytest.mark.live
def test_live_orcid():
    # chercheur fictif officiel d'ORCID, conçu pour les tests
    results = search("Josiah Carberry")
    assert any(r.data.get("orcid") == "0000-0002-1825-0097" for r in results)
    [missing] = search("Zorbak Quilmendre")
    assert missing.exists is False

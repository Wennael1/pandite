"""Référentiel auteurs HAL simulé, puis l'API publique."""
import asyncio

import httpx
import pytest

from app.core.inputs import parse_input
from app.core.models import InputType
from app.modules import name_hal


def search(raw, handler=None):
    async def go():
        transport = httpx.MockTransport(handler) if handler else None
        async with httpx.AsyncClient(transport=transport) as client:
            return await name_hal.run(parse_input(raw, InputType.NAME), client)
    return asyncio.run(go())


DOCS = [
    {"docid": "111-0", "firstName_s": "Zorbak", "lastName_s": "Quilmendre", "fullName_s": "Zorbak Quilmendre",
     "valid_s": "INCOMING"},
    {"docid": "111-5", "firstName_s": "Zorbak", "lastName_s": "Quilmendre", "fullName_s": "Zorbak Quilmendre",
     "valid_s": "PREFERRED", "idHal_s": "zorbak-quilmendre", "orcidId_s": ["https://orcid.org/0000-0000-0000-000X"],
     "emailDomain_s": ["univ-exemple.fr", "univ-exemple.fr"]},
    {"docid": "222-0", "firstName_s": "Zorbak", "lastName_s": "Quilmendre", "fullName_s": "Zorbak Quilmendre",
     "valid_s": "INCOMING"},
    {"docid": "333-0", "firstName_s": "Paul", "lastName_s": "Quilmendre", "fullName_s": "Paul Quilmendre"},
]


def test_people_grouped():
    def handler(request):
        assert request.url.host == "api.archives-ouvertes.fr"
        assert request.url.params["q"] == 'fullName_t:"Zorbak Quilmendre"'
        return httpx.Response(200, json={"response": {"numFound": 4, "docs": DOCS}})

    results = search("Zorbak Quilmendre", handler)
    assert len(results) == 2  # 111 (deux formes, dont une avec idHal) et 222
    first = results[0]
    assert first.data["id_hal"] == "zorbak-quilmendre" and first.data["orcid"] == ["0000-0000-0000-000X"]
    assert first.data["email_domains"] == ["univ-exemple.fr"]
    assert first.url == "https://hal.science/search/index/?q=authIdHal_s%3Azorbak-quilmendre"
    assert all(r.confirmation == "possible" and r.category == "info" for r in results)


@pytest.mark.parametrize("response,exists", [
    (httpx.Response(200, json={"response": {"numFound": 0, "docs": []}}), False),
    (httpx.Response(500), None),
    (httpx.Response(200, text="<html>"), None),
])
def test_tri_state(response, exists):
    assert search("Zorbak Quilmendre", lambda _: response)[0].exists is exists


@pytest.mark.live
def test_live_hal():
    results = search("Pierre Bourdieu")
    assert any(r.data.get("id_hal") == "pierre-bourdieu" for r in results)
    [missing] = search("Zorbak Quilmendre")
    assert missing.exists is False

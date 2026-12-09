"""Personnes theses.fr simulées, puis l'API publique."""
import asyncio

import httpx
import pytest

from app.core.inputs import parse_input
from app.core.models import InputType
from app.modules import name_theses


def search(raw, handler=None):
    async def go():
        transport = httpx.MockTransport(handler) if handler else None
        async with httpx.AsyncClient(transport=transport) as client:
            return await name_theses.run(parse_input(raw, InputType.NAME), client)
    return asyncio.run(go())


PEOPLE = [{"id": "00000000X", "nom": "Quilmendre", "prenom": "Zorbak", "roles": {"Auteur / Autrice": 1},
           "theses": ["2001XXXX0001"], "disciplines": ["Botanique"], "etablissements": ["Rennes 1"], "has_idref": True},
          {"id": "000000011", "nom": "Quilmendre", "prenom": "Zorbak", "roles": {"Directeur / Directrice": 4},
           "theses": ["a", "b", "c", "d"], "disciplines": [], "etablissements": ["Lyon 2"]},
          {"id": "000000022", "nom": "Autrenom", "prenom": "Zorbak", "roles": {}, "theses": []}]


def test_candidates_and_keyword():
    def handler(request):
        assert request.url.host == "theses.fr" and request.url.params["q"] == "Zorbak Quilmendre"
        return httpx.Response(200, json={"totalHits": 3, "personnes": PEOPLE})

    results = search("Zorbak Quilmendre, Rennes", handler)
    assert [r.data["id"] for r in results] == ["00000000X", "000000011"]
    first = results[0]
    assert first.url == "https://theses.fr/00000000X" and first.data["roles"] == {"Auteur / Autrice": 1}
    assert "mot-clé" in first.data["criteria"] and first.confirmation == "possible"


@pytest.mark.parametrize("response,exists", [
    (httpx.Response(200, json={"totalHits": 0, "personnes": []}), False),
    (httpx.Response(503), None),
    (httpx.Response(200, text="<html>"), None),
])
def test_tri_state(response, exists):
    assert search("Zorbak Quilmendre", lambda _: response)[0].exists is exists


@pytest.mark.live
def test_live_theses():
    results = search("Pierre Bourdieu")
    assert any(r.data.get("id") == "027715078" for r in results)
    [missing] = search("Zorbak Quilmendre")
    assert missing.exists is False

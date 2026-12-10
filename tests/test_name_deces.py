"""Fichier des décès (matchID) avec réponses simulées, puis l'API publique."""
import asyncio

import httpx
import pytest

from app.core.inputs import parse_input
from app.core.models import InputType
from app.modules import name_deces


def search(raw, handler=None):
    async def go():
        transport = httpx.MockTransport(handler) if handler else None
        async with httpx.AsyncClient(transport=transport) as client:
            return await name_deces.run(parse_input(raw, InputType.NAME), client)
    return asyncio.run(go())


def person(pid, first, last, birth="19400101", death="20100203", dept="29", city="Brest"):
    loc = {"city": [city], "departmentCode": dept, "country": "France"}
    return {"id": pid, "name": {"first": first, "last": last}, "sex": "M",
            "birth": {"date": birth, "location": loc}, "death": {"date": death, "age": 70, "location": loc}}


PERSONS = [person("idAAAAAA01", ["Zorbak", "Paul"], "Quilmendre"),
           person("idAAAAAA02", ["Zorbak"], "Quilmendre", birth="19300000", dept="56", city="Vannes"),
           person("idAAAAAA03", ["Paul"], "Quilmendre")]  # prénom différent : écarté


def handler(request):
    assert request.url.host == "deces.matchid.io"
    assert request.url.params["fuzzy"] == "false"
    if request.url.params["lastName"] == "Quilmendre":
        assert request.url.params["firstName"] == "Zorbak"
        return httpx.Response(200, json={"response": {"total": 3, "persons": PERSONS}})
    return httpx.Response(200, json={"response": {"total": 0, "persons": []}})


def test_exact_candidates_and_keyword():
    results = search("Zorbak Quilmendre, Vannes", handler)
    assert [r.data["id"] for r in results] == ["idAAAAAA02", "idAAAAAA01"]  # mot-clé concordant d'abord
    first = results[0]
    assert first.exists is True and first.category == "info" and first.confirmation == "possible"
    assert first.data["naissance"] == "1930-00-00" and first.data["lieu_deces"] == "Vannes (56)"
    assert "mot-clé" in first.data["criteria"]
    assert first.evidence_url == "https://deces.matchid.io/deces/api/v1/id/idAAAAAA02"
    assert first.platform == "Décès INSEE : Zorbak Quilmendre (1930 – 2010)"


def test_two_splits_are_queried():
    seen = []

    def h(request):
        seen.append((request.url.params["firstName"], request.url.params["lastName"]))
        return httpx.Response(200, json={"response": {"total": 0, "persons": []}})

    [result] = search("Zorbak Paul Quilmendre", h)
    assert seen == [("Zorbak Paul", "Quilmendre"), ("Zorbak", "Paul Quilmendre")]
    assert result.exists is False


@pytest.mark.parametrize("response", [httpx.Response(429), httpx.Response(200, json={"error": "x"}),
                                      httpx.Response(200, text="<html>")])
def test_unknown(response):
    [result] = search("Zorbak Quilmendre", lambda _: response)
    assert result.exists is None and result.error


@pytest.mark.live
def test_live_matchid():
    results = search("Jacques Chirac")
    assert any(r.exists and r.data.get("deces", "").startswith("2019") for r in results), results
    [missing] = search("Zorbak Quilmendre")
    assert missing.exists is False

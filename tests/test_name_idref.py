"""Notices IdRef simulées, puis l'API publique."""
import asyncio

import httpx
import pytest

from app.core.inputs import parse_input
from app.core.models import InputType
from app.modules import name_idref


def search(raw, handler=None):
    async def go():
        transport = httpx.MockTransport(handler) if handler else None
        async with httpx.AsyncClient(transport=transport) as client:
            return await name_idref.run(parse_input(raw, InputType.NAME), client)
    return asyncio.run(go())


DOCS = [{"ppn_z": "000000001", "affcourt_z": "Quilmendre, Zorbak (1950-2010 ; botaniste)", "bestnom_s": ["quilmendre"],
         "bestprenom_s": ["zorbak"], "naissance_s": ["19500101"], "deces_s": ["20100101"]},
        {"ppn_z": "000000002", "affcourt_z": "Quilmendre, Zorbak (19..-....)", "bestnom_s": ["quilmendre"],
         "bestprenom_s": ["zorbak"]},
        {"ppn_z": "000000003", "affcourt_z": "Quilmendre, Paul", "bestnom_s": ["quilmendre"], "bestprenom_s": ["paul"]}]


def test_candidates():
    def handler(request):
        assert request.url.host == "www.idref.fr"
        assert request.url.params["q"] == 'persname_t:("Quilmendre" AND "Zorbak")'
        return httpx.Response(200, json={"response": {"numFound": 3, "docs": DOCS}})

    results = search("Zorbak Quilmendre, 2010", handler)
    assert [r.data["ppn"] for r in results] == ["000000001", "000000002"]
    assert results[0].url == "https://www.idref.fr/000000001" and results[0].data["deces"] == "2010"
    assert results[0].category == "info" and results[0].confirmation == "possible"


def test_query_is_sanitized():
    assert name_idref._term('Quil"mendre) OR *:*') == '"Quil mendre  OR"'
    assert name_idref._term("d'Arc-Ève") == "\"d'Arc-Ève\""


@pytest.mark.parametrize("response", [httpx.Response(500), httpx.Response(200, text="<html>")])
def test_unknown(response):
    [result] = search("Zorbak Quilmendre", lambda _: response)
    assert result.exists is None


@pytest.mark.live
def test_live_idref():
    results = search("Pierre Bourdieu")
    assert any(r.data.get("ppn") == "027715078" for r in results)
    [missing] = search("Zorbak Quilmendre")
    assert missing.exists is False

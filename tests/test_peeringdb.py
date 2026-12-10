"""PeeringDB (via l'ASN RIPEstat) : réponses simulées + test réel."""
import asyncio

import httpx
import pytest

from app.core import store
from app.core.inputs import parse_input
from app.modules.peeringdb import run

OVERVIEW = {"status": "ok", "data": {"announced": True, "resource": "9.9.0.0/16",
                                     "asns": [{"asn": 64999, "holder": "OPERATEUR-INVENTE"}]}}
NET = {"data": [{"asn": 64999, "name": "Opérateur Inventé", "aka": "", "website": "https://operateur-invente.fr",
                 "info_type": "Cable/DSL/ISP", "info_types": ["Cable/DSL/ISP"], "info_scope": "Regional",
                 "policy_general": "Selective", "ix_count": 3, "fac_count": 2, "created": "2015-04-01T10:00:00Z"}]}


@pytest.fixture(autouse=True)
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "pandite.db")
    store.init()


def _run(raw, net_response):
    def handler(request):
        if request.url.host == "stat.ripe.net":
            return httpx.Response(200, json=OVERVIEW)
        assert request.url.params["asn"] == "64999"
        return net_response

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            return await run(parse_input(raw), c)
    return asyncio.run(go())


def test_registered_network():
    (r,) = _run("9.9.9.9", httpx.Response(200, json=NET))
    assert r.exists is True and r.category == "info" and r.url == "https://www.peeringdb.com/asn/64999"
    assert r.data["nom"] == "Opérateur Inventé" and r.data["type"] == "Cable/DSL/ISP"
    assert r.data["politique_peering"] == "Selective" and r.data["inscrit_le"] == "2015-04-01"
    assert "aussi_appele" not in r.data


def test_unregistered_network_is_absent_not_error():
    (r,) = _run("9.9.9.9", httpx.Response(404, json={"data": [], "meta": {"error": "Entity not found"}}))
    assert r.exists is False and r.error is None and r.url is None


def test_peeringdb_down_is_unknown():
    (r,) = _run("9.9.9.9", httpx.Response(429, text="slow down"))
    assert r.exists is None and "429" in r.error


@pytest.mark.live
def test_live_google_dns():
    async def go():
        async with httpx.AsyncClient() as c:
            return await run(parse_input("8.8.8.8"), c)
    (r,) = asyncio.run(go())
    assert r.exists is True and r.data["asn"] == "AS15169" and r.data["nom"] == "Google LLC"

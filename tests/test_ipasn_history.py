"""CIRCL IP ASN History : réponses simulées + test réel."""
import asyncio
import json

import httpx
import pytest

from app.core import store
from app.core.inputs import parse_input
from app.modules.ipasn_history import periods, run

RESP = {
    "2026-12-08T12:00:00": {"asn": "64999", "prefix": "9.9.0.0/16", "source": "caida"},
    "2026-12-07T12:00:00": {"asn": "64999", "prefix": "9.9.0.0/16", "source": "caida"},
    "2026-12-06T12:00:00": {"asn": "64888", "prefix": "9.9.0.0/16", "source": "caida"},
    "2026-12-05T12:00:00": {"asn": "64888", "prefix": "9.9.0.0/16", "source": "caida"},
    "2026-12-05T00:00:00": {"asn": "3356", "prefix": "9.0.0.0/8", "source": "ripe_rrc00"},  # ignoré
}


@pytest.fixture(autouse=True)
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "pandite.db")
    store.init()


def _run(raw, handler):
    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            return await run(parse_input(raw), c)
    return asyncio.run(go())[0]


def test_periods_group_consecutive_days():
    ps = periods(RESP)
    assert [(p["asn"], p["first"], p["last"], p["days"]) for p in ps] == [
        ("64999", "2026-12-07", "2026-12-08", 2), ("64888", "2026-12-05", "2026-12-06", 2)]


def test_asn_change_detected():
    def handler(request):
        body = json.loads(request.content)
        assert request.method == "POST" and body["source"] == "caida" and body["address_family"] == "v4"
        return httpx.Response(200, json={"meta": body, "response": RESP})
    r = _run("9.9.9.9", handler)
    assert r.exists is True and r.category == "info"
    assert r.data["changement_d_asn"] == "AS64888 → AS64999"
    assert r.data["periodes"][0] == "AS64999 · 9.9.0.0/16 · 2026-12-07 → 2026-12-08 (2 relevés)"


def test_never_routed_is_absent():
    resp = {"2026-12-08T12:00:00": {"asn": "0", "prefix": "0.0.0.0/0", "source": "caida"}}
    r = _run("9.9.9.9", lambda req: httpx.Response(200, json={"meta": {}, "response": resp}))
    assert r.exists is False and r.data["periodes"][0].startswith("non routée")


def test_service_error_is_unknown():
    r = _run("9.9.9.9", lambda req: httpx.Response(500, text="<html>error</html>"))
    assert r.exists is None


@pytest.mark.live
def test_live_cloudflare_dns():
    async def go():
        async with httpx.AsyncClient() as c:
            return await run(parse_input("1.1.1.1"), c)
    r = asyncio.run(go())[0]
    assert r.exists is True and r.data["periodes"][0].startswith("AS13335 · 1.1.1.0/24")

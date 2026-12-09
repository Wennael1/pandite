"""RIPEstat (préfixe, ASN, historique d'origine) : réponses simulées + test réel."""
import asyncio

import httpx
import pytest

from app.core import store
from app.core.inputs import parse_input
from app.modules.ripestat import origins, run


def _ok(data):
    return {"status": "ok", "status_code": 200, "data": data}


OVERVIEW = _ok({"announced": True, "resource": "9.9.0.0/16", "asns": [{"asn": 64999, "holder": "OPERATEUR-INVENTE"}],
                "block": {"resource": "9.0.0.0/8", "desc": "Administered by ARIN"}})
HISTORY = _ok({"by_origin": [
    {"origin": "64999", "prefixes": [{"prefix": "9.9.0.0/16", "timelines": [
        {"starttime": "2019-01-01T00:00:00", "endtime": "2026-12-01T00:00:00"}]}]},
    {"origin": "64888", "prefixes": [{"prefix": "9.9.0.0/16", "timelines": [
        {"starttime": "2010-01-01T00:00:00", "endtime": "2018-06-30T23:59:59"}]}]},
    {"origin": "64777", "prefixes": [{"prefix": "9.0.0.0/8", "timelines": [  # fuite de 5 jours : écartée
        {"starttime": "2015-03-01T00:00:00", "endtime": "2015-03-05T23:59:59"}]}]},
]})


@pytest.fixture(autouse=True)
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "pandite.db")
    store.init()


def _run(raw, handler, forced=None):
    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            return await run(parse_input(raw, forced), c)
    return asyncio.run(go())


def test_origins_drop_short_announcements():
    got = origins(HISTORY["data"])
    assert [o["asn"] for o in got] == ["64999", "64888"]
    assert got[1]["first"] == "2010-01-01" and got[1]["last"] == "2018-06-30"


def test_ip_prefix_asn_and_history():
    def handler(request):
        name = request.url.path.split("/")[2]
        if name == "prefix-overview":
            return httpx.Response(200, json=OVERVIEW)
        if name == "routing-history":
            return httpx.Response(200, json=HISTORY)
        holder = {"AS64999": "OPERATEUR-INVENTE", "AS64888": "ANCIEN-OPERATEUR-INVENTE"}[request.url.params["resource"]]
        return httpx.Response(200, json=_ok({"holder": holder}))
    r = _run("9.9.9.9", handler)[0]
    assert r.exists is True and r.category == "info"
    assert r.data["prefixe"] == "9.9.0.0/16" and r.data["asn"] == ["AS64999 · OPERATEUR-INVENTE"]
    assert r.data["historique_origines"] == [
        "AS64999 · OPERATEUR-INVENTE · 9.9.0.0/16 · 2019-01-01 → 2026-12-01 (actuel)",
        "AS64888 · ANCIEN-OPERATEUR-INVENTE · 9.9.0.0/16 · 2010-01-01 → 2018-06-30"]
    assert r.data["changements_d_origine"] == 1


def test_not_announced_is_absent():
    def handler(request):
        return httpx.Response(200, json=_ok({"announced": False, "asns": [], "block": {}}))
    assert _run("9.9.9.9", handler)[0].exists is False


def test_history_failure_keeps_overview():
    def handler(request):
        if "routing-history" in request.url.path:
            return httpx.Response(500, json={"status": "error"})
        return httpx.Response(200, json=OVERVIEW)
    r = _run("9.9.9.9", handler)[0]
    assert r.exists is True and "historique_indisponible" in r.data


def test_api_down_is_unknown():
    r = _run("9.9.9.9", lambda req: httpx.Response(429, text="slow"))[0]
    assert r.exists is None and "429" in r.error


def test_private_ip_skipped():
    r = _run("10.1.2.3", lambda req: httpx.Response(500))[0]
    assert r.exists is None and "privée" in r.error


@pytest.mark.live
def test_live_cloudflare_dns():
    async def go():
        async with httpx.AsyncClient() as c:
            return await run(parse_input("1.1.1.1"), c)
    r = asyncio.run(go())[0]
    assert r.data["prefixe"] == "1.1.1.0/24" and r.data["asn"][0].startswith("AS13335")
    assert r.data["historique_origines"][0].startswith("AS13335") and "(actuel)" in r.data["historique_origines"][0]
    assert any(line.startswith("AS15169") for line in r.data["historique_origines"])

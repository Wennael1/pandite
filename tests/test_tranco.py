"""Tranco : réponses simulées + test réel."""
import asyncio

import httpx
import pytest

from app.core import store
from app.core.inputs import parse_input
from app.core.models import InputType
from app.modules.tranco import run


@pytest.fixture(autouse=True)
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "pandite.db")
    store.init()


def _run(raw, handler):
    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            return await run(parse_input(raw, InputType.DOMAIN), c)
    return asyncio.run(go())[0]


def test_ranked_registrable_domain():
    def handler(request):
        assert request.url.path == "/api/ranks/domain/exemple-invente.fr"  # www. retiré
        return httpx.Response(200, json={"domain": "exemple-invente.fr", "ranks": [
            {"date": "2026-12-08", "rank": 9000}, {"date": "2026-12-07", "rank": 8500}, {"date": "2026-11-10", "rank": 9900}]})
    r = _run("www.exemple-invente.fr", handler)
    assert r.exists is True and r.category == "info"
    assert (r.data["rang"], r.data["date"], r.data["meilleur_rang"]) == (9000, "2026-12-08", 8500)
    assert r.data["periode"] == "2026-11-10 → 2026-12-08"


def test_unranked_is_absent():
    r = _run("exemple-invente.fr", lambda req: httpx.Response(200, json={"ranks": [], "domain": "exemple-invente.fr"}))
    assert r.exists is False and "1 million" in r.data["note"]


def test_rate_limited_is_unknown():
    r = _run("exemple-invente.fr", lambda req: httpx.Response(429, text="<html>429 Too Many Requests</html>"))
    assert r.exists is None and "429" in r.error


@pytest.mark.live
def test_live_python_org():
    async def go():
        async with httpx.AsyncClient() as c:
            return await run(parse_input("python.org", InputType.DOMAIN), c)
    r = asyncio.run(go())[0]
    assert (r.exists is True and r.data["rang"] < 100_000) or "429" in (r.error or "")

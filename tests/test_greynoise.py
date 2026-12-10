"""GreyNoise Community : réponses simulées + test réel."""
import asyncio

import httpx
import pytest

from app.core import store
from app.core.inputs import parse_input
from app.modules.greynoise import run


@pytest.fixture(autouse=True)
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "pandite.db")
    store.init()


def _run(raw, handler):
    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            return await run(parse_input(raw), c)
    return asyncio.run(go())[0]


def test_noise_ip():
    body = {"ip": "9.9.9.1", "noise": True, "riot": False, "classification": "malicious", "name": "unknown",
            "link": "https://viz.greynoise.io/ip/9.9.9.1", "last_seen": "2026-12-01", "message": "Success"}
    r = _run("9.9.9.1", lambda req: httpx.Response(200, json=body))
    assert r.exists is True and r.category == "info"
    assert r.data["classification"] == "malicious" and r.data["last_seen"] == "2026-12-01"
    assert "balayer" in r.data["lecture"]


def test_404_json_means_never_seen_and_is_cached():
    calls = []

    def handler(req):
        calls.append(req)
        return httpx.Response(404, json={"ip": "9.9.9.2", "noise": False, "riot": False,
                                         "message": "IP not observed scanning the internet."})
    r = _run("9.9.9.2", handler)
    assert r.exists is False and r.error is None and "jamais" in r.data["vue"]
    assert _run("9.9.9.2", handler).exists is False and len(calls) == 1  # quota bas : cache


def test_404_without_json_is_unknown():
    r = _run("9.9.9.3", lambda req: httpx.Response(404, text="<html>not found</html>"))
    assert r.exists is None


def test_quota_is_unknown():
    r = _run("9.9.9.4", lambda req: httpx.Response(429, json={"message": "rate limit"}))
    assert r.exists is None and "429" in r.error


def test_private_ip_not_sent():
    r = _run("10.1.2.3", lambda req: pytest.fail("aucune requête attendue"))
    assert r.exists is None


@pytest.mark.live
def test_live_google_dns_never_seen():
    async def go():
        async with httpx.AsyncClient() as c:
            return await run(parse_input("8.8.8.8"), c)
    r = asyncio.run(go())[0]
    assert r.exists is False or "429" in (r.error or "")

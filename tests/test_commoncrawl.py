"""Common Crawl (index CDX) : réponses simulées + test réel."""
import asyncio
import json

import httpx
import pytest

from app.core import store
from app.core.inputs import parse_input
from app.core.models import InputType
from app.modules.commoncrawl import run

D = "exemple-invente.fr"
COLLS = [{"id": "CC-MAIN-2026-47", "name": "November 2026 Index", "cdx-api": "https://index.commoncrawl.org/CC-MAIN-2026-47-index",
          "from": "2026-11-06T12:17:38", "to": "2026-11-19T07:53:09"},
         {"id": "CC-MAIN-2026-43", "cdx-api": "https://index.commoncrawl.org/CC-MAIN-2026-43-index"}]
LINES = "\n".join(json.dumps(x) for x in [
    {"url": f"http://{D}/", "timestamp": "20261106154953", "status": "301"},
    {"url": f"https://{D}/", "timestamp": "20261106154953", "status": "200"},
    {"url": f"https://{D}/?ref=ailleurs", "timestamp": "20261107000000", "status": "200"},
    {"url": f"https://blog.{D}/article", "timestamp": "20261110000000", "status": "200"},
])


@pytest.fixture(autouse=True)
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "pandite.db")
    store.init()


def _run(raw, cdx_response):
    def handler(request):
        if request.url.path == "/collinfo.json":
            return httpx.Response(200, json=COLLS)
        assert request.url.path == "/CC-MAIN-2026-47-index" and request.url.params["matchType"] == "domain"
        return cdx_response

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            return await run(parse_input(raw, InputType.DOMAIN if "@" not in raw else None), c)
    return asyncio.run(go())


def test_captures_summary():
    (r,) = _run(D, httpx.Response(200, text=LINES))
    assert r.exists is True and r.category == "info"
    assert r.data["collecte"] == "November 2026 Index (2026-11-06 → 2026-11-19)"
    assert r.data["hotes"] == [f"blog.{D}", D]
    assert r.data["exemples"] == [f"https://{D}/", f"https://blog.{D}/article"]
    assert r.data["periode"] == "2026-11-06 → 2026-11-10"


def test_no_capture_is_absent():
    (r,) = _run(D, httpx.Response(404, json={"message": f"No Captures found for: {D}"}))
    assert r.exists is False


def test_gateway_error_is_unknown():
    (r,) = _run(D, httpx.Response(502, text="<html>502 Bad Gateway</html>"))
    assert r.exists is None and "502" in r.error


def test_webmail_skipped():
    assert _run("quelquun@gmail.com", httpx.Response(500)) == []


@pytest.mark.live
def test_live_python_org():
    async def go():
        async with httpx.AsyncClient() as c:
            return await run(parse_input("python.org", InputType.DOMAIN), c)
    (r,) = asyncio.run(go())
    # serveur d'index instable : un 502 / 504 donne « inconnu », jamais « absent »
    assert (r.exists is True and "www.python.org" in r.data["hotes"]) or (r.exists is None and r.error)

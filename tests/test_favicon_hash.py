"""Empreinte de favicon (format Shodan) depuis la Wayback Machine : réponses simulées + test réel."""
import asyncio

import httpx
import pytest

from app.core import store
from app.core.inputs import parse_input
from app.core.models import InputType
from app.modules.favicon_hash import murmur3_32, run, shodan_hash

ICON = b"\x00\x00\x01\x00" + bytes(range(256)) * 4


@pytest.fixture(autouse=True)
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "pandite.db")
    store.init()


def _run(raw, handler):
    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            return await run(parse_input(raw, InputType.DOMAIN), c)
    return asyncio.run(go())[0]


def test_murmur3_matches_reference_values():
    # valeurs de la bibliothèque mmh3 (mmh3.hash)
    assert murmur3_32(b"") == 0
    assert murmur3_32(b"foo") == -156908512
    assert murmur3_32(b"abcde") == -392455434


def test_archived_icon_gives_shodan_link_and_never_contacts_site():
    hosts = []

    def handler(request):
        hosts.append(request.url.host)
        assert request.url.path.endswith("id_/https://exemple-invente.fr/favicon.ico")
        return httpx.Response(200, content=ICON, headers={"content-type": "image/x-icon"})
    r = _run("exemple-invente.fr", handler)
    h = shodan_hash(ICON)
    assert hosts == ["web.archive.org"]
    assert r.exists is True and r.data["empreinte_shodan"] == h and r.data["filtre"] == f"http.favicon.hash:{h}"
    assert r.url == f"https://www.shodan.io/search?query=http.favicon.hash%3A{h}"


def test_html_instead_of_icon_falls_back_to_www_then_absent():
    paths = []

    def handler(request):
        paths.append(request.url.path)
        return httpx.Response(200, text="<html>page</html>", headers={"content-type": "text/html"})
    r = _run("exemple-invente.fr", handler)
    assert r.exists is False and any("www.exemple-invente.fr" in p for p in paths)


def test_wayback_down_is_unknown():
    r = _run("exemple-invente.fr", lambda req: httpx.Response(503))
    assert r.exists is None and "503" in r.error


@pytest.mark.live
def test_live_python_org():
    async def go():
        async with httpx.AsyncClient() as c:
            return await run(parse_input("python.org", InputType.DOMAIN), c)
    r = asyncio.run(go())[0]
    assert (r.exists is True and isinstance(r.data["empreinte_shodan"], int)) or r.exists is None

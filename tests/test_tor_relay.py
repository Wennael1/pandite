"""Tor (liste des sorties + Onionoo) : réponses simulées + test réel."""
import asyncio

import httpx
import pytest

from app.core import store
from app.core.inputs import parse_input
from app.modules.tor_relay import matching_relays, run

EXITS = "9.9.9.1\n9.9.9.20\n"
ONIONOO = {"relays": [
    {"nickname": "RelaisInvente", "or_addresses": ["9.9.9.1:9001", "[2001:db8::1]:9001"], "exit_addresses": ["9.9.9.1"],
     "first_seen": "2025-01-01 00:00:00", "last_seen": "2026-12-09 00:00:00", "running": True,
     "flags": ["Exit", "Running"], "as": "AS64999", "as_name": "HEBERGEUR-INVENTE", "country": "fr"},
    {"nickname": "Voisin", "or_addresses": ["9.9.9.10:443"], "running": True},  # même début d'adresse
]}


@pytest.fixture(autouse=True)
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "pandite.db")
    store.init()


def _handler(exits=EXITS, oo=ONIONOO):
    def handler(request):
        if request.url.host == "check.torproject.org":
            return exits if isinstance(exits, httpx.Response) else httpx.Response(200, text=exits)
        return oo if isinstance(oo, httpx.Response) else httpx.Response(200, json=oo)
    return handler


def _run(raw, handler):
    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            return await run(parse_input(raw), c)
    return asyncio.run(go())[0]


def test_prefix_matches_are_filtered():
    assert [r["nickname"] for r in matching_relays(ONIONOO, "9.9.9.1")] == ["RelaisInvente"]
    assert [r["nickname"] for r in matching_relays(ONIONOO, "2001:db8::1")] == ["RelaisInvente"]


def test_exit_relay():
    r = _run("9.9.9.1", _handler())
    assert r.exists is True and r.data["sortie_tor_actuelle"] is True
    assert r.data["relais"][0].startswith("RelaisInvente · actif · Exit, Running · vu de 2025-01-01")
    assert r.data["as"] == "AS64999" and "ne désigne personne" in r.data["note"]


def test_not_tor():
    r = _run("9.9.9.2", _handler(oo={"relays": []}))
    assert r.exists is False and r.data["sortie_tor_actuelle"] is False


def test_onionoo_down_keeps_exit_list():
    r = _run("9.9.9.20", _handler(oo=httpx.Response(503)))
    assert r.exists is True and "Onionoo : HTTP 503" in r.data["sources_en_echec"]


def test_both_down_is_unknown():
    r = _run("9.9.9.2", _handler(exits=httpx.Response(500), oo=httpx.Response(500)))
    assert r.exists is None


@pytest.mark.live
def test_live_known_exit_and_google():
    async def go(raw):
        async with httpx.AsyncClient() as c:
            return (await run(parse_input(raw), c))[0]
    assert asyncio.run(go("8.8.8.8")).exists is False
    # une sortie de la liste officielle du moment (les sorties changent : on ne fige pas d'adresse)
    exits = httpx.get("https://check.torproject.org/torbulkexitlist", timeout=20).text.split()
    assert asyncio.run(go(exits[0])).exists is True

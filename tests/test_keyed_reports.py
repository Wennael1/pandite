"""Exemples des API de renseignement rejoués hors ligne."""
import asyncio

import httpx
import pytest

from app.core import sessions, store
from app.core.inputs import parse_input
from app.modules import abuseipdb, otx


@pytest.fixture
def session(tmp_path, monkeypatch):
    monkeypatch.setattr(sessions, "DATA_DIR", tmp_path)
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "pandite.db")
    store.init()
    session = sessions.Session(sessions.new_sid())
    sessions.set_current(session)
    yield session
    sessions.set_current(None)


def test_abuseipdb_report(session):
    # Enveloppe et champs de https://docs.abuseipdb.com/#check-endpoint, valeurs inventées.
    session.set_key("abuseipdb", "cle-fictive")
    requests = []

    def respond(request):
        requests.append(request)
        return httpx.Response(200, json={"data": {
            "ipAddress": "192.0.2.1", "abuseConfidenceScore": 0, "totalReports": 1,
            "isp": "FAI fictif", "usageType": "Data Center/Web Hosting/Transit", "isTor": False,
        }})

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            query = parse_input("192.0.2.1")
            first, = await abuseipdb.run(query, client)
            cached, = await abuseipdb.run(query, client)
            assert first == cached
            session.set_key("abuseipdb", "autre-cle-fictive")
            await abuseipdb.run(query, client)
            return first

    result = asyncio.run(run())
    assert len(requests) == 2
    assert requests[0].method == "GET"
    assert str(requests[0].url) == "https://api.abuseipdb.com/api/v2/check?ipAddress=192.0.2.1&maxAgeInDays=90"
    assert [r.headers["Key"] for r in requests] == ["cle-fictive", "autre-cle-fictive"]
    assert result.exists is True and result.category == "info"
    assert result.url == "https://www.abuseipdb.com/check/192.0.2.1"
    assert result.data == {"score_abus": 0, "signalements": 1, "fai": "FAI fictif",
                           "type_usage": "Data Center/Web Hosting/Transit", "tor": False}


@pytest.mark.parametrize(("http_status", "cause", "error"), [
    (None, "action_required", None),
    (401, "action_required", "clé invalide"),
    (403, "action_required", "clé invalide"),
    (429, "quota", "quota atteint"),
])
def test_key_and_quota_status(session, http_status, cause, error):
    if http_status is not None:
        session.set_key("abuseipdb", "cle-fictive")
    requests = []

    def respond(request):
        requests.append(request)
        return httpx.Response(http_status)

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            return await abuseipdb.run(parse_input("198.51.100.1"), client)

    result, = asyncio.run(run())
    assert len(requests) == int(http_status is not None)
    assert result.exists is None and result.category == "info"
    assert (result.status_detail, result.error) == (cause, error)
    if cause == "action_required":
        assert result.url == "/comptes#abuseipdb"
    if http_status is None:
        assert result.data["_action_message"] == "clé requise"


@pytest.mark.parametrize(("target", "section", "web_section"), [
    ("example.com", "domain", "domain"), ("192.0.2.1", "IPv4", "ip"),
])
def test_otx_report(session, target, section, web_section):
    session.set_key("otx", "cle-fictive-otx")
    requests = []

    def respond(request):
        requests.append(request)
        # Champs tags et references du SDK OTX, enveloppe pulse_info observée sur /general.
        return httpx.Response(200, json={"indicator": target, "type": section, "pulse_info": {
            "count": 2, "pulses": [
                {"tags": ["exemple", "test"], "references": ["https://example.com/note"]},
                {"tags": ["test"], "references": ["https://example.com/note", "javascript:void(0)"]},
            ], "references": [], "related": {},
        }})

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            query = parse_input(target)
            first, = await otx.run(query, client)
            cached, = await otx.run(query, client)
            assert first == cached
            return first

    result = asyncio.run(run())
    request, = requests
    assert request.method == "GET"
    assert str(request.url) == f"https://otx.alienvault.com/api/v1/indicators/{section}/{target}/general"
    assert request.headers["X-OTX-API-KEY"] == "cle-fictive-otx"
    assert result.exists is True and result.category == "info"
    assert result.url == f"https://otx.alienvault.com/indicator/{web_section}/{target}"
    assert result.data == {"pulses": 2, "tags": ["exemple", "test"], "references": ["https://example.com/note"]}

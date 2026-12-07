"""crt.sh : parsing hors ligne + un test réseau réel."""
import asyncio

import httpx
import pytest

from app.core.inputs import parse_input
from app.modules.crtsh import parse, run

ROWS = [
    {"id": 1, "name_value": "a.example.com\n*.example.com", "common_name": "a.example.com",
     "issuer_name": "C=US, O=Let's Encrypt, CN=R3", "not_before": "2024-01-01T00:00:00", "not_after": "2024-04-01T00:00:00"},
    {"id": 2, "name_value": "someone@example.com\nevil.com\nB.Example.com", "common_name": "b.example.com",
     "issuer_name": "C=US, O=DigiCert Inc, CN=DigiCert TLS", "not_before": "2025-01-01T00:00:00", "not_after": "2026-01-01T00:00:00"},
]


def test_parse_filters_emails_and_foreign_hosts():
    d = parse(ROWS, "example.com")
    assert d["subdomains"] == ["a.example.com", "b.example.com", "example.com"]
    assert d["total_certs"] == 2
    # plus récent d'abord, une ligne lisible par certificat
    assert d["recent_certs"][0] == "2025-01-01 → 2026-01-01 · b.example.com · DigiCert Inc DigiCert TLS"
    assert d["recent_certs"][1].startswith("2024-01-01 → 2024-04-01 · a.example.com")


def test_crtsh_and_subdomains_share_one_request(tmp_path, monkeypatch):
    """Les modules crtsh et subdomains lancés ensemble : une seule requête crt.sh (limitée par crt.sh)."""
    from app.core import store
    from app.modules import subdomains
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "pandite.db")
    calls = []

    async def handler(request):
        calls.append(request.url)
        await asyncio.sleep(0.05)
        return httpx.Response(200, json=ROWS)

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            params = {"q": "%.example.com", "output": "json"}
            return await asyncio.gather(run(parse_input("example.com"), c),
                                        subdomains._cached_json(c, "crtsh", subdomains.CRTSH, params, 40, retry=False))
    mine, (rows, err) = asyncio.run(go())
    assert len(calls) == 1 and err is None and rows == ROWS
    assert mine[0].exists is True and mine[0].data["total_certs"] == 2


def test_each_caller_waits_its_own_time(tmp_path, monkeypatch):
    """subdomains (attente courte) abandonne ; crtsh (attente longue) reçoit quand même la réponse."""
    from app.core import store
    from app.modules import subdomains
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "pandite.db")

    async def handler(request):
        await asyncio.sleep(0.3)
        return httpx.Response(200, json=ROWS)

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            params = {"q": "%.example.com", "output": "json"}
            short = subdomains._cached_json(c, "crtsh", subdomains.CRTSH, params, 5, retry=False, wait=0.05)
            return await asyncio.gather(short, run(parse_input("example.com"), c))
    (rows, err), mine = asyncio.run(go())
    assert rows is None and "délai" in err
    assert mine[0].exists is True and mine[0].data["total_certs"] == 2


def test_unexpected_payload_is_unknown(tmp_path, monkeypatch):
    from app.core import store
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "pandite.db")

    async def go():
        transport = httpx.MockTransport(lambda r: httpx.Response(200, json={"error": "busy"}))
        async with httpx.AsyncClient(transport=transport) as c:
            return await run(parse_input("example.com"), c)
    assert asyncio.run(go())[0].exists is None


@pytest.mark.live
def test_live_python_org():
    async def go():
        async with httpx.AsyncClient() as c:
            return await run(parse_input("someone@python.org"), c)
    r = asyncio.run(go())[0]
    if r.exists is None:  # crt.sh est souvent surchargé : on ne fait pas échouer la suite pour ça
        import pytest
        pytest.skip(f"crt.sh indisponible : {r.error}")
    assert r.exists is True
    assert "docs.python.org" in r.data["subdomains"]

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

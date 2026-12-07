"""Tests réseau réels : ipwho.is + PTR."""
import asyncio

import httpx
import pytest

from app.core.inputs import parse_input
from app.core.models import InputType
from app.modules.ip_info import run


def _run(raw, forced=None):
    async def go():
        async with httpx.AsyncClient(timeout=15) as c:
            return await run(parse_input(raw, forced), c)
    return asyncio.run(go())


def test_one_ip_down_keeps_the_others(monkeypatch):
    """Hors ligne : ipwho.is injoignable pour une IP ; les autres résultats restent."""
    from app.modules import ip_info

    async def resolve(resolver, domain):
        return ["1.1.1.1", "1.0.0.1"]

    async def no_ptr(resolver, ip):
        return []
    monkeypatch.setattr(ip_info, "_resolve", resolve)
    monkeypatch.setattr(ip_info, "_ptr", no_ptr)

    def handler(request):
        if request.url.path == "/1.0.0.1":
            raise httpx.ConnectTimeout("délai")
        return httpx.Response(200, json={"success": True, "connection": {"asn": 13335}})

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            return await run(parse_input("example.com", InputType.DOMAIN), c)
    by_ip = {r.data["ip"]: r for r in asyncio.run(go())}
    assert by_ip["1.1.1.1"].exists is True and by_ip["1.1.1.1"].data["asn"] == "AS13335"
    assert by_ip["1.0.0.1"].exists is None and "injoignable" in by_ip["1.0.0.1"].error


@pytest.mark.live
def test_google_dns():
    r = _run("8.8.8.8")[0]
    assert r.exists is True
    assert r.data["asn"] == "AS15169"
    assert r.data["country_code"] == "US"
    assert r.data["ptr"] == ["dns.google"]
    assert r.domain == "google.com"


@pytest.mark.live
def test_private_ip_skips_geoloc():
    r = _run("192.168.1.10")[0]
    assert r.exists is None and "privée" in r.error


@pytest.mark.live
def test_domain_resolves_ips():
    rs = _run("one.one.one.one", InputType.DOMAIN)
    assert rs and all(r.data["resolved_from"] == "one.one.one.one" for r in rs)
    assert {r.data["ip"] for r in rs} & {"1.1.1.1", "1.0.0.1"}
    assert all(r.data["asn"] == "AS13335" for r in rs if r.exists)

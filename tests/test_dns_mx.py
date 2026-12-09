"""Tests réseau réels du module DNS."""
import asyncio

import httpx
import pytest

from app.core.inputs import parse_input
from app.core.models import InputType
from app.modules.dns_mx import run


def _run(email):
    async def go():
        async with httpx.AsyncClient() as c:
            return await run(parse_input(email), c)
    return asyncio.run(go())[0]


class _FakeResolver:
    """Résolveur simulé : {(nom, type): réponse ou exception à lever}."""
    table: dict = {}

    def __init__(self):
        self.lifetime = 0

    async def resolve(self, name, rtype):
        import dns.resolver
        value = self.table.get((name, rtype), dns.resolver.NoAnswer())
        if isinstance(value, Exception):
            raise value
        return value


def _offline(monkeypatch, table, raw="exemple-invente.fr"):
    from app.modules import dns_mx
    _FakeResolver.table = table
    monkeypatch.setattr(dns_mx.dns.asyncresolver, "Resolver", _FakeResolver)

    async def go():
        return await run(parse_input(raw, InputType.DOMAIN), None)
    return asyncio.run(go())[0]


def test_nxdomain_nodata_and_error_are_distinct(monkeypatch):
    import dns.exception
    import dns.resolver

    class _Txt:
        strings = (b"v=spf1 -all",)
    d = "exemple-invente.fr"
    r = _offline(monkeypatch, {(d, "TXT"): [_Txt()], (d, "NS"): dns.exception.Timeout(),
                               (f"_dmarc.{d}", "TXT"): dns.resolver.NXDOMAIN()})
    st = r.data["dns_status"]
    assert r.exists is True
    assert st["mx"] == "nodata" and st["txt"] == "ok" and st["dmarc"] == "nxdomain"
    assert st["ns"].startswith("erreur") and r.data["dns_errors"] == ["ns"]
    assert r.data["spf"] == "v=spf1 -all"


def test_nxdomain_means_absent(monkeypatch):
    import dns.resolver
    r = _offline(monkeypatch, {("exemple-invente.fr", "MX"): dns.resolver.NXDOMAIN()})
    assert r.exists is False and r.data["nxdomain"] is True


def test_servfail_is_unknown_not_absent(monkeypatch):
    import dns.resolver
    r = _offline(monkeypatch, {("exemple-invente.fr", "MX"): dns.resolver.NoNameservers()})
    assert r.exists is None and "SERVFAIL" in r.error and "nxdomain" not in r.data


def test_webmail_skipped():
    async def go():
        return await run(parse_input("someone@gmail.com"), None)
    assert asyncio.run(go()) == []  # décrit Google, pas la personne


@pytest.mark.live
def test_gmail_has_mx_spf_dmarc():
    r = _run("someone@google.com")
    assert r.exists is True
    assert any("google.com" in mx for mx in r.data["mx"])
    assert r.data["spf"].startswith("v=spf1")
    assert r.data["dmarc"].lower().startswith("v=dmarc1")


@pytest.mark.live
def test_nonexistent_domain():
    r = _run("x@does-not-exist.invalid")
    assert r.exists is False and r.data["nxdomain"] is True


@pytest.mark.live
def test_gmail_full_records():
    d = _run("someone@google.com").data
    assert d["ns"] and all(ns.endswith("google.com") for ns in d["ns"])
    assert d["soa"].startswith("ns1.google.com · contact dns-admin@google.com · série ")
    assert any("pki.goog" in c for c in d["caa"])
    assert d["cname"] == []  # pas de CNAME à l'apex


@pytest.mark.live
def test_domain_input():
    async def go():
        async with httpx.AsyncClient() as c:
            return await run(parse_input("python.org", InputType.DOMAIN), c)
    r = asyncio.run(go())[0]
    assert r.exists is True and r.platform == "DNS python.org"
    assert r.data["ns"] and r.data["a"]
    assert r.data["dns_status"]["a"] == "ok" and r.data["dns_status"]["cname"] == "nodata"


@pytest.mark.live
def test_domain_without_mx_still_exists():
    async def go():
        async with httpx.AsyncClient() as c:
            return await run(parse_input("example.com", InputType.DOMAIN), c)
    r = asyncio.run(go())[0]
    assert r.exists is True  # example.com : MX nul (RFC 7505) mais le domaine existe

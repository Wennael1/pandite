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


@pytest.mark.live
def test_domain_without_mx_still_exists():
    async def go():
        async with httpx.AsyncClient() as c:
            return await run(parse_input("example.com", InputType.DOMAIN), c)
    r = asyncio.run(go())[0]
    assert r.exists is True  # example.com : MX nul (RFC 7505) mais le domaine existe

"""Politiques de messagerie (MTA-STS, TLS-RPT, BIMI, DKIM) : réponses DNS simulées + un test réel."""
import asyncio

import dns.exception
import dns.resolver
import pytest

from app.core.inputs import parse_input
from app.core.models import InputType
from app.modules import email_policy
from app.modules.email_policy import CANARY, parse_bimi, parse_tlsrpt, run

D = "exemple-invente.fr"


class _Txt:
    def __init__(self, text):
        self.strings = (text.encode(),)


class _FakeResolver:
    table: dict = {}

    def __init__(self):
        self.lifetime = 0

    async def resolve(self, name, rtype):
        value = self.table.get(name, dns.resolver.NXDOMAIN())
        if isinstance(value, Exception):
            raise value
        return [_Txt(t) for t in value]


def _run(monkeypatch, table, raw=D, forced=InputType.DOMAIN):
    _FakeResolver.table = table
    monkeypatch.setattr(email_policy.dns.asyncresolver, "Resolver", _FakeResolver)
    return asyncio.run(run(parse_input(raw, forced), None))


def test_parsers():
    assert parse_tlsrpt("v=TLSRPTv1; rua=mailto:a@exemple-invente.fr, https://r.exemple-invente.fr/x") == [
        "mailto:a@exemple-invente.fr", "https://r.exemple-invente.fr/x"]
    assert parse_bimi("v=BIMI1; l=https://exemple-invente.fr/logo.svg; a=") == {"logo": "https://exemple-invente.fr/logo.svg"}


def test_policies_and_dkim_provider(monkeypatch):
    r = _run(monkeypatch, {
        f"_mta-sts.{D}": ["v=STSv1; id=20260101;"],
        f"_smtp._tls.{D}": ["v=TLSRPTv1; rua=mailto:tls@exemple-invente.fr"],
        f"default._bimi.{D}": ["v=BIMI1; l=https://exemple-invente.fr/l.svg; a=https://exemple-invente.fr/c.pem"],
        f"google._domainkey.{D}": ["v=DKIM1; k=rsa; p=MIGfMA0GCSqGSIb3"],
        f"s1._domainkey.{D}": ["v=DKIM1; k=rsa; p="],
        f"selector1._domainkey.{D}": dns.resolver.NoAnswer(),
    })[0]
    d = r.data
    assert r.exists is True and r.category == "info"
    assert d["mta_sts"].startswith("v=STSv1") and d["tls_rpt_rapports"] == ["mailto:tls@exemple-invente.fr"]
    assert d["bimi_logo"].endswith("l.svg") and d["bimi_certificat_vmc"].endswith("c.pem")
    assert d["dkim_selecteurs"] == ["google (Google Workspace)", "s1 · clé révoquée"]
    assert d["fournisseur_probable"] == ["Google Workspace"]


def test_wildcard_domainkey_hides_selector_list(monkeypatch):
    table = {f"{s}._domainkey.{D}": ["v=DKIM1; p="] for s in (*email_policy.DKIM_SELECTORS, CANARY)}
    r = _run(monkeypatch, table)[0]
    assert r.data["dkim_joker"] == "v=DKIM1; p=" and "dkim_selecteurs" not in r.data


def test_nothing_published_is_absent(monkeypatch):
    r = _run(monkeypatch, {})[0]
    assert r.exists is False and r.error is None


def test_dns_errors_are_unknown(monkeypatch):
    class _All(dict):
        def get(self, *a):
            return dns.exception.Timeout()
    r = _run(monkeypatch, _All())[0]
    assert r.exists is None and "injoignable" in r.error


def test_webmail_skipped(monkeypatch):
    assert _run(monkeypatch, {}, "quelquun@gmail.com", None) == []


@pytest.mark.live
def test_live_gmail_and_python_org():
    g = asyncio.run(run(parse_input("gmail.com", InputType.DOMAIN), None))[0]
    assert g.exists is True and g.data["mta_sts"].startswith("v=STSv1") and "tls_rpt" in g.data
    p = asyncio.run(run(parse_input("python.org", InputType.DOMAIN), None))[0]
    assert "Google Workspace" in p.data.get("fournisseur_probable", [])
    e = asyncio.run(run(parse_input("example.com", InputType.DOMAIN), None))[0]
    assert "dkim_joker" in e.data

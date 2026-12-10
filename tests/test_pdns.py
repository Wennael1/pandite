"""DNS passif (Mnemonic, Robtex) : réponses simulées + tests réels."""
import asyncio
import json

import httpx
import pytest

from app.core import store
from app.core.inputs import parse_input
from app.core.models import InputType
from app.modules.pdns import merge, norm_value, parse_mnemonic, run

D = "exemple-invente.fr"

MNEMONIC_DOMAIN = {"responseCode": 200, "count": 3, "data": [
    {"query": D, "answer": "203.0.113.7", "rrtype": "a", "times": 12, "firstSeenTimestamp": 0,
     "createdTimestamp": 1700000000000, "lastSeenTimestamp": 0, "lastUpdatedTimestamp": 1790000000000},
    {"query": D, "answer": "2001:db8:0000::0001", "rrtype": "aaaa", "times": 3,
     "firstSeenTimestamp": 1710000000000, "lastSeenTimestamp": 1720000000000},
    {"query": f"www.{D}", "answer": "203.0.113.8", "rrtype": "a", "times": 1,
     "firstSeenTimestamp": 1710000000000, "lastSeenTimestamp": 1720000000000},
]}
MNEMONIC_EMPTY = {"responseCode": 200, "count": 0, "data": [],
                  "messages": [{"messageTemplate": "object.not.found", "type": "INFO"}]}


@pytest.fixture(autouse=True)
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "pandite.db")
    store.init()


def _run(raw, forced, handler):
    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            return await run(parse_input(raw, forced), c)
    return asyncio.run(go())[0]


def test_parse_and_normalize():
    rows = parse_mnemonic(MNEMONIC_DOMAIN)
    assert rows[0]["first"] == "2023-11-14" and rows[0]["last"] == "2026-09-21"  # repli createdTimestamp
    assert rows[1]["value"] == "2001:db8::1"
    assert norm_value("NS", "NS1.Exemple-Invente.fr.") == "ns1.exemple-invente.fr"


def test_merge_widens_dates_and_cumulates_sources():
    a = {"type": "A", "name": D, "value": "203.0.113.7", "first": "2024-01-01", "last": "2024-06-01",
         "count": 2, "sources": ["Mnemonic"]}
    b = {**a, "first": "2023-01-01", "last": "2024-03-01", "count": 5, "sources": ["Robtex"]}
    (m,) = merge([a], [b])
    assert (m["first"], m["last"], m["count"], m["sources"]) == ("2023-01-01", "2024-06-01", 7, ["Mnemonic", "Robtex"])


def test_domain_history_mnemonic():
    def handler(request):
        if request.url.host == "api.mnemonic.no":
            return httpx.Response(200, json=MNEMONIC_DOMAIN)
        return httpx.Response(200, text="[]")
    r = _run(D, InputType.DOMAIN, handler)
    assert r.exists is True and r.category == "info"
    assert r.data["ip_passees"] == ["2001:db8::1", "203.0.113.7"]  # www.* n'est pas le domaine demandé
    assert r.data["enregistrements"][0].startswith("A 203.0.113.7 · 2023-11-14 → 2026-09-21 · Mnemonic")


ROBTEX_DOMAIN = "\n".join(json.dumps(x) for x in [
    {"rrname": D, "rrdata": "203.0.113.7", "rrtype": "A", "time_first": 1600000000, "time_last": 1795000000, "count": 4},
    {"rrname": D, "rrdata": "ns1.hebergeur-invente.net", "rrtype": "NS", "time_first": 1600000000,
     "time_last": 1795000000, "count": 2},
]) + "\n"


def test_robtex_crosscheck_and_partial_failure():
    def handler(request):
        if request.url.host == "api.mnemonic.no":
            return httpx.Response(200, json=MNEMONIC_DOMAIN)
        assert request.url.path == f"/pdns/forward/{D}"
        return httpx.Response(200, text=ROBTEX_DOMAIN)
    r = _run(D, InputType.DOMAIN, handler)
    assert r.data["sources"] == ["Mnemonic", "Robtex"] and r.data["vus_par_plusieurs_sources"] == 1
    a = next(x for x in r.data["enregistrements"] if x.startswith("A 203.0.113.7"))
    assert a == "A 203.0.113.7 · 2020-09-13 → 2026-11-18 · Mnemonic + Robtex"
    assert any(x.startswith("NS ns1.hebergeur-invente.net") for x in r.data["enregistrements"])

    def robtex_down(request):
        if request.url.host == "api.mnemonic.no":
            return httpx.Response(200, json=MNEMONIC_DOMAIN)
        return httpx.Response(503, text="busy")
    store.init()
    r2 = _run("autre-invente.fr", InputType.DOMAIN, robtex_down)
    assert r2.data["sources"] == ["Mnemonic"] and "Robtex : HTTP 503" in r2.data["sources_en_echec"]


def test_robtex_reverse_for_ip():
    def handler(request):
        if request.url.host == "api.mnemonic.no":
            return httpx.Response(200, json=MNEMONIC_EMPTY)
        assert request.url.path == "/pdns/reverse/8.8.4.4"
        return httpx.Response(200, text=json.dumps({"rrname": f"mail.{D}", "rrdata": "8.8.4.4", "rrtype": "A",
                                                    "time_first": 1700000000, "time_last": 1700000000, "count": 1}))
    r = _run("8.8.4.4", None, handler)
    assert r.exists is True and r.data["noms_ayant_pointe_ici"] == 1
    assert r.data["exemples"] == [f"A mail.{D} · 2023-11-14 → 2023-11-14 · Robtex"]


def test_unknown_domain_is_absent():
    def handler(request):
        if request.url.host == "api.mnemonic.no":
            return httpx.Response(200, json=MNEMONIC_EMPTY)
        return httpx.Response(200, text="[]")
    r = _run(D, InputType.DOMAIN, handler)
    assert r.exists is False and r.error is None


def test_source_down_is_unknown():
    def handler(request):
        return httpx.Response(429, text="slow down")
    r = _run(D, InputType.DOMAIN, handler)
    assert r.exists is None and "429" in r.error


def test_mnemonic_402_waits_once_then_retries(monkeypatch):
    from app.modules import pdns
    waits = []

    async def fake_sleep(s):
        waits.append(s)
    monkeypatch.setattr(pdns.asyncio, "sleep", fake_sleep)
    calls = {"n": 0}
    limited = {"responseCode": 402, "count": 0, "data": None, "metaData": {"millisUntilResourcesAvailable": 1500},
               "messages": [{"messageTemplate": "resource.limit.exceeded"}]}

    def handler(request):
        if request.url.host == "api.mnemonic.no":
            calls["n"] += 1
            return httpx.Response(402, json=limited) if calls["n"] == 1 else httpx.Response(200, json=MNEMONIC_DOMAIN)
        return httpx.Response(200, text="[]")
    r = _run(D, InputType.DOMAIN, handler)
    assert waits == [1.5] and r.exists is True and "Mnemonic" in r.data["sources"]

    def long_wait(request):
        if request.url.host == "api.mnemonic.no":
            return httpx.Response(402, json={**limited, "metaData": {"millisUntilResourcesAvailable": 60000}})
        return httpx.Response(200, text="[]")
    r2 = _run("autre-invente.fr", InputType.DOMAIN, long_wait)
    assert "Mnemonic : quota dépassé (HTTP 402)" in r2.data["sources_en_echec"]


def test_private_ip_skipped():
    r = _run("192.168.1.10", None, lambda req: httpx.Response(500))
    assert r.exists is None and "privée" in r.error


@pytest.mark.live
def test_live_python_org_and_reverse():
    async def go(raw, forced):
        async with httpx.AsyncClient() as c:
            return (await run(parse_input(raw, forced), c))[0]
    r = asyncio.run(go("python.org", InputType.DOMAIN))
    assert r.exists is True and any(ip.startswith("151.101.") for ip in r.data["ip_passees"])
    rev = asyncio.run(go("151.101.128.223", None))
    assert rev.exists is True and any("python" in line or "pypi" in line for line in rev.data["exemples"])
    none = asyncio.run(go("zzqxnonexist-pandite-0912.com", InputType.DOMAIN))
    assert none.exists is False
    ex = asyncio.run(go("example.com", InputType.DOMAIN))
    assert "Robtex" in ex.data["sources"] and ex.data["vus_par_plusieurs_sources"] > 0

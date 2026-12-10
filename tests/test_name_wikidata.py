"""Wikidata simulé, puis l'API publique (PANDITE_CONTACT requis pour le test live)."""
import asyncio
import os

import httpx
import pytest

from app.core.http import PANDITE_UA
from app.core.inputs import parse_input
from app.core.models import InputType
from app.core.sessions import Session, set_current
from app.core.status import annotate
from app.modules import name_wikidata


def search(raw, handler=None, session=None):
    async def go():
        set_current(session)
        transport = httpx.MockTransport(handler) if handler else None
        async with httpx.AsyncClient(transport=transport) as client:
            return await name_wikidata.run(parse_input(raw, InputType.NAME), client)
    return asyncio.run(go())


def snak(value):
    return {"mainsnak": {"datavalue": {"value": value}}}


ENTITIES = {
    "Q101": {"labels": {"fr": {"language": "fr", "value": "Zorbak Quilmendre"}},
             "descriptions": {"fr": {"value": "botaniste fictif"}}, "aliases": {},
             "claims": {"P569": [snak({"time": "+1950-03-04T00:00:00Z"})], "P2037": [snak("zorbak-gh")],
                        "P4033": [snak("zorbak@social.example.org")], "P2002": [snak("bad handle!")]}},
    "Q102": {"labels": {"en": {"value": "Z. Quilmendre"}}, "aliases": {"fr": [{"value": "Zorbak Quilmendre"}]},
             "claims": {}},
    "Q103": {"labels": {"fr": {"value": "Paul Quilmendre"}}, "claims": {}},
}


def handler(request):
    assert request.url.host == "www.wikidata.org"
    assert request.headers["user-agent"].endswith("(+https://example.org/contact)")
    if request.url.params["action"] == "query":
        assert request.url.params["srsearch"] == '"Zorbak Quilmendre" haswbstatement:P31=Q5'
        return httpx.Response(200, json={"query": {"search": [{"title": q} for q in ENTITIES]}})
    assert request.url.params["ids"] == "Q101|Q102|Q103"
    return httpx.Response(200, json={"entities": ENTITIES})


def test_candidates_and_accounts(monkeypatch):
    monkeypatch.setenv("PANDITE_CONTACT", "https://example.org/contact")
    results = search("Zorbak Quilmendre", handler)
    assert [r.data["qid"] for r in results] == ["Q101", "Q102"]
    first = results[0]
    assert first.url == "https://www.wikidata.org/wiki/Q101" and first.data["naissance"] == "1950"
    assert first.data["comptes"] == {"GitHub": ["zorbak-gh"], "Mastodon": ["zorbak@social.example.org"]}
    assert [(p.value, p.domain, p.strong) for p in first.pivots] == [
        ("zorbak-gh", "github.com", False), ("zorbak", "social.example.org", False)]
    assert first.confirmation == "possible"


def test_contact_required(monkeypatch):
    monkeypatch.delenv("PANDITE_CONTACT", raising=False)
    [result] = search("Zorbak Quilmendre", lambda _: pytest.fail("aucune requête sans contact"))
    annotate(result, name_wikidata.NAME)
    assert result.exists is None and result.status_detail == "action_required"
    assert result.url == "/comptes#wikimedia"


def test_session_contact_has_priority_over_environment(tmp_path, monkeypatch):
    monkeypatch.setattr("app.core.sessions.DATA_DIR", tmp_path)
    monkeypatch.setenv("PANDITE_CONTACT", "operateur@example.invalid")
    session = Session("w" * 43)
    session.set_wikimedia_contact("contact@example.invalid")
    seen = []

    def handle(request):
        seen.append(request.headers["user-agent"])
        return httpx.Response(200, json={"query": {"search": []}})

    search("Zorbak Quilmendre", handle, session)
    search("Zorbak Quilmendre", handle, Session("x" * 43))
    session.set_wikimedia_contact(None)
    search("Zorbak Quilmendre", handle, session)
    assert seen == [
        f"{PANDITE_UA} (+contact@example.invalid)",
        f"{PANDITE_UA} (+operateur@example.invalid)",
        f"{PANDITE_UA} (+operateur@example.invalid)",
    ]


def test_legacy_http_environment_contact(monkeypatch):
    monkeypatch.setenv("PANDITE_CONTACT", "http://example.invalid/contact")

    def handle(request):
        assert request.headers["user-agent"].endswith("(+http://example.invalid/contact)")
        return httpx.Response(200, json={"query": {"search": []}})

    assert search("Zorbak Quilmendre", handle)[0].exists is False


@pytest.mark.parametrize("response,exists", [
    (httpx.Response(200, json={"query": {"search": []}}), False),
    (httpx.Response(403, text="Please respect our robot policy"), None),
    (httpx.Response(200, text="<html>"), None),
])
def test_tri_state(monkeypatch, response, exists):
    monkeypatch.setenv("PANDITE_CONTACT", "https://example.org/contact")
    assert search("Zorbak Quilmendre", lambda _: response)[0].exists is exists


@pytest.mark.live
def test_live_wikidata():
    if not os.getenv("PANDITE_CONTACT"):
        pytest.skip("PANDITE_CONTACT requis (politique User-Agent de Wikimedia)")
    results = search("Linus Torvalds")
    found = next(r for r in results if r.data.get("qid") == "Q34253")
    assert any(p.domain == "github.com" for p in found.pivots)
    [missing] = search("Zorbak Quilmendre")
    assert missing.exists is False

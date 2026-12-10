"""Recherche Bluesky par nom : réponses simulées de searchActors et AppView publique."""
import asyncio

import httpx
import pytest

from app.core.inputs import parse_input
from app.core.models import InputType
from app.modules import bluesky_search


def search(value, handler=None):
    async def go():
        transport = httpx.MockTransport(handler) if handler else None
        async with httpx.AsyncClient(transport=transport) as client:
            return await bluesky_search.run(parse_input(value, InputType.NAME), client)
    return asyncio.run(go())


def actor(handle, name, **extra):
    return {"did": "did:plc:aaaaaaaaaaaaaaaaaaaaaaaa", "handle": handle, "displayName": name, **extra}


def test_keeps_only_name_matches():
    def handler(request):
        assert request.url.path == "/xrpc/app.bsky.actor.searchActors"
        assert request.url.params["q"] == "Élodie Fictivon"
        return httpx.Response(200, json={"actors": [
            actor("cite-le-nom.bsky.social", "Autre personne", description="fan d'Élodie Fictivon"),
            actor("efictivon.example.org", "Elodie FICTIVON (compte perso)"),
            actor("elodiefictivon.bsky.social", ""),
            actor("elodie-fictivon.bsky.social", "Élodie Fictivon", description="Lyon"),
            actor("sans-did.bsky.social", "Élodie Fictivon", did="pas-un-did"),
        ]})

    results = search("Élodie Fictivon, Lyon", handler)
    assert [r.data["handle"] for r in results] == [
        "elodie-fictivon.bsky.social", "efictivon.example.org", "elodiefictivon.bsky.social"]
    first = results[0]
    assert first.exists is True and first.confirmation == "possible"
    assert first.url == "https://bsky.app/profile/elodie-fictivon.bsky.social"
    assert first.data["name_match"] == "nom affiché identique" and first.data["keyword_in_bio"] is True
    assert [(p.value, p.strong) for p in first.pivots] == [("elodie-fictivon", False)]
    assert results[1].pivots == [] and results[2].data["name_match"] == "prénom et nom dans le pseudo"


def test_no_match_is_not_found():
    results = search("Zqxwvy Plorkenstein", lambda _: httpx.Response(200, json={"actors": []}))
    assert len(results) == 1 and results[0].exists is False


@pytest.mark.parametrize("response", [httpx.Response(429), httpx.Response(200, json={"oops": 1}),
                                      httpx.Response(200, text="<html>")])
def test_errors_are_unknown(response):
    assert search("Élodie Fictivon", lambda _: response)[0].exists is None


@pytest.mark.live
def test_live_search():
    assert any(r.data.get("handle") == "pfrazee.com" for r in search("Paul Frazee"))
    assert search("Zqxwvy Plorkenstein")[0].exists is False

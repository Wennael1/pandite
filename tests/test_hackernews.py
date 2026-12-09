"""Profil Hacker News simulé, puis l'API publique."""
import asyncio

import httpx
import pytest

from app.core.inputs import parse_input
from app.core.models import InputType
from app.modules import hackernews


def lookup(value, handler=None):
    async def go():
        transport = httpx.MockTransport(handler) if handler else None
        async with httpx.AsyncClient(transport=transport) as client:
            return (await hackernews.run(parse_input(value, InputType.USERNAME), client))[0]
    return asyncio.run(go())


def test_profile_and_bio_pivots():
    def handler(request):
        assert request.url.path == "/v0/user/panditezzq.json"
        return httpx.Response(200, json={
            "id": "panditezzq", "created": 1600000000, "karma": 12,
            "about": "Bonjour<p>compte.fictif@example.org<p>aka zorbak_q &amp; autres"})

    result = lookup("panditezzq", handler)
    assert result.exists is True
    assert result.data["created"] == "2020-09-13T12:26:40+00:00"
    assert result.data["bio"] == "Bonjour\ncompte.fictif@example.org\naka zorbak_q & autres"
    assert {(p.type, p.value) for p in result.pivots} == {(InputType.EMAIL, "compte.fictif@example.org"),
                                                         (InputType.USERNAME, "zorbak_q")}


@pytest.mark.parametrize("response,exists", [
    (httpx.Response(200, text="null"), False),
    (httpx.Response(200, json={"id": "Panditezzq"}), None),
    (httpx.Response(503), None),
    (httpx.Response(200, text="<html>"), None),
])
def test_tri_state(response, exists):
    assert lookup("panditezzq", lambda _: response).exists is exists


@pytest.mark.live
def test_live_hackernews():
    found = lookup("pg")
    assert found.exists is True and found.data["created"].startswith("2006")
    assert lookup("panditezzq70851").exists is False

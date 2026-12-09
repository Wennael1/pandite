"""Profil Lichess simulé, puis l'API publique."""
import asyncio

import httpx
import pytest

from app.core.inputs import parse_input
from app.core.models import InputType
from app.modules import lichess


def lookup(value, handler=None):
    async def go():
        transport = httpx.MockTransport(handler) if handler else None
        async with httpx.AsyncClient(transport=transport) as client:
            return (await lichess.run(parse_input(value, InputType.USERNAME), client))[0]
    return asyncio.run(go())


PROFILE = {"id": "panditezzq", "username": "Panditezzq", "createdAt": 1600000000000, "seenAt": 1700000000000,
           "profile": {"realName": "Compte fictif", "flag": "FR",
                       "links": "github.com/zorbak-gh\nhttps://twitter.com/zorbak_x\nyoutube.com/user/ANCIEN\nexample.org/blog"},
           "streamer": {"twitch": {"channel": "https://www.twitch.tv/zorbak_stream"}}}


def test_profile_and_links():
    def handler(request):
        assert request.url.path == "/api/user/panditezzq"
        return httpx.Response(200, json=PROFILE)

    result = lookup("panditezzq", handler)
    assert result.exists is True and result.url == "https://lichess.org/@/Panditezzq"
    assert result.data["created"] == "2020-09-13T12:26:40+00:00" and result.data["full_name"] == "Compte fictif"
    assert [(p.value, p.domain) for p in result.pivots] == [
        ("zorbak-gh", "github.com"), ("zorbak_x", "x.com"), ("zorbak_stream", "twitch.tv")]
    assert all(p.profile_link and not p.strong for p in result.pivots)


def test_closed_account():
    result = lookup("panditezzq", lambda _: httpx.Response(200, json={"id": "panditezzq", "username": "panditezzq",
                                                                      "disabled": True}))
    assert result.exists is True and result.data["closed"] is True


@pytest.mark.parametrize("response,exists", [
    (httpx.Response(404, json={"error": "Not found"}), False),
    (httpx.Response(404, text="<html>"), None),
    (httpx.Response(429), None),
    (httpx.Response(200, json={"username": "autre"}), None),
])
def test_tri_state(response, exists):
    assert lookup("panditezzq", lambda _: response).exists is exists


@pytest.mark.live
def test_live_lichess():
    found = lookup("thibault")
    assert found.exists is True, found.error
    assert found.data["created"].startswith("2010")
    assert lookup("panditezzq70851").exists is False

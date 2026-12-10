"""Profil Chess.com simulé, puis l'API publique."""
import asyncio

import httpx
import pytest

from app.core.inputs import parse_input
from app.core.models import InputType
from app.modules import chesscom


def lookup(value, handler=None):
    async def go():
        transport = httpx.MockTransport(handler) if handler else None
        async with httpx.AsyncClient(transport=transport) as client:
            return (await chesscom.run(parse_input(value, InputType.USERNAME), client))[0]
    return asyncio.run(go())


PROFILE = {"player_id": 99, "username": "panditezzq", "name": "Compte fictif",
           "url": "https://www.chess.com/member/Panditezzq", "country": "https://api.chess.com/pub/country/FR",
           "joined": 1600000000, "last_online": 1700000000, "twitch_url": "https://twitch.tv/zorbak_stream",
           "streaming_platforms": [{"type": "twitch", "channel_url": "https://twitch.tv/zorbak_stream"},
                                   {"type": "youtube", "channel_url": "https://www.youtube.com/@zorbak.yt"},
                                   {"type": "youtube", "channel_url": "https://www.youtube.com/channel/UCabc"},
                                   {"type": "x", "channel_url": "https://evil.example.org/x"}]}


def test_profile_and_channels():
    def handler(request):
        assert request.url.path == "/pub/player/panditezzq"
        assert request.headers["user-agent"]
        return httpx.Response(200, json=PROFILE)

    result = lookup("Panditezzq", handler)
    assert result.exists is True and result.url == "https://www.chess.com/member/Panditezzq"
    assert result.data["created"] == "2020-09-13T12:26:40+00:00" and result.data["country"] == "FR"
    assert [(p.value, p.domain, p.strong, p.profile_link) for p in result.pivots] == [
        ("zorbak_stream", "twitch.tv", False, True), ("zorbak.yt", "youtube.com", False, True)]


@pytest.mark.parametrize("response,exists", [
    (httpx.Response(404, json={"code": 0, "message": 'User "panditezzq" not found.'}), False),
    (httpx.Response(403, text="<title>Just a moment...</title>"), None),
    (httpx.Response(429), None),
    (httpx.Response(200, json={"username": "autre"}), None),
])
def test_tri_state(response, exists):
    assert lookup("panditezzq", lambda _: response).exists is exists


@pytest.mark.live
def test_live_chesscom():
    found = lookup("hikaru")
    assert found.exists is True, found.error
    assert found.data["created"].startswith("2014")
    assert lookup("panditezzq70851").exists is False

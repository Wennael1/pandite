"""Chaîne Kick simulée, puis l'API publique."""
import asyncio

import httpx
import pytest

from app.core.inputs import parse_input
from app.core.models import InputType
from app.modules import kick


def lookup(value, handler=None):
    async def go():
        transport = httpx.MockTransport(handler) if handler else None
        async with httpx.AsyncClient(transport=transport) as client:
            return (await kick.run(parse_input(value, InputType.USERNAME), client))[0]
    return asyncio.run(go())


CHANNEL = {"id": 1, "slug": "panditezzq", "is_banned": False, "verified": False, "followers_count": 3,
           "user": {"username": "Panditezzq", "bio": "Chaîne fictive", "instagram": "zorbak_ig/", "twitter": "zorbak_x",
                    "youtube": "channel/UCabc", "discord": "zorbak", "tiktok": "", "facebook": ""}}


def test_channel_and_socials():
    def handler(request):
        assert request.url.path == "/api/v2/channels/Panditezzq"
        return httpx.Response(200, json=CHANNEL)

    result = lookup("Panditezzq", handler)
    assert result.exists is True and result.url == "https://kick.com/panditezzq"
    assert result.data["socials"] == {"twitter": "zorbak_x", "instagram": "zorbak_ig", "youtube": "channel/UCabc",
                                      "discord": "zorbak"}
    assert [(p.value, p.domain) for p in result.pivots] == [("zorbak_x", "x.com"), ("zorbak_ig", "instagram.com")]
    assert all(p.profile_link and not p.strong for p in result.pivots)


@pytest.mark.parametrize("response,exists", [
    (httpx.Response(404, json={"error": "Not Found", "message": "Channel not found.", "status": 404}), False),
    (httpx.Response(403, text="<title>Just a moment...</title>"), None),
    (httpx.Response(429), None),
    (httpx.Response(200, json={"slug": "autre"}), None),
])
def test_tri_state(response, exists):
    assert lookup("panditezzq", lambda _: response).exists is exists


@pytest.mark.live
def test_live_kick():
    found = lookup("xqc")
    assert found.exists is True, found.error
    assert any(p.domain == "x.com" for p in found.pivots)
    assert lookup("panditezzq70851").exists is False

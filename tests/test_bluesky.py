"""Profils Bluesky simulés et AppView publique."""
import asyncio

import httpx
import pytest

from app.core.inputs import parse_input
from app.modules import bluesky


def lookup(value, handler=None):
    async def go():
        transport = httpx.MockTransport(handler) if handler else None
        async with httpx.AsyncClient(transport=transport) as client:
            return (await bluesky.run(parse_input(value), client))[0]
    return asyncio.run(go())


@pytest.mark.parametrize("value,handle", [
    ("@pandite-demo", "pandite-demo.bsky.social"),
    ("@pandite.example.org", "pandite.example.org"),
])
def test_profile(value, handle):
    def handler(request):
        assert request.url.params["actor"] == handle
        return httpx.Response(200, json={
            "handle": handle, "did": "did:plc:aaaaaaaaaaaaaaaaaaaaaaaa",
            "createdAt": "2025-01-02T03:04:05.000Z", "followersCount": 0,
            "avatar": "https://example.org/avatar.png",
        })

    result = lookup(value, handler)
    assert result.exists is True
    assert result.url == f"https://bsky.app/profile/{handle}"
    assert result.data == {
        "username": value[1:], "handle": handle, "did": "did:plc:aaaaaaaaaaaaaaaaaaaaaaaa",
        "created": "2025-01-02T03:04:05.000Z", "followers_count": 0,
        "avatar": "https://example.org/avatar.png",
    }


@pytest.mark.parametrize("status,payload,exists", [
    (400, {"error": "InvalidRequest", "message": "Profile not found"}, False),
    (400, {"error": "InvalidRequest", "message": "Something else"}, None),
    (200, {"handle": "autre.example.org", "did": "did:plc:aaaaaaaaaaaaaaaaaaaaaaaa"}, None),
    (429, {}, None),
])
def test_tri_state(status, payload, exists):
    assert lookup("panditezzq70851", lambda _: httpx.Response(status, json=payload)).exists is exists


@pytest.mark.live
def test_live_appview():
    assert lookup("@bsky.app").data.get("did", "").startswith("did:")
    assert lookup("pandite-zzq-70851").exists is False

"""Profils Bluesky simulés, journal PLC simulé et AppView publique."""
import asyncio

import httpx
import pytest

from app.core.inputs import parse_input
from app.modules import bluesky

DID = "did:plc:aaaaaaaaaaaaaaaaaaaaaaaa"


def lookup(value, handler=None):
    async def go():
        transport = httpx.MockTransport(handler) if handler else None
        async with httpx.AsyncClient(transport=transport) as client:
            return (await bluesky.run(parse_input(value), client))[0]
    return asyncio.run(go())


def audit(*ops):
    return [{"did": DID, "operation": op, "nullified": nullified, "createdAt": f"2024-0{i + 1}-02T03:04:05.000Z"}
            for i, (op, nullified) in enumerate(ops)]


@pytest.mark.parametrize("value,handle", [
    ("@pandite-demo", "pandite-demo.bsky.social"),
    ("@pandite.example.org", "pandite.example.org"),
])
def test_profile(value, handle):
    def handler(request):
        if request.url.host == "plc.directory":
            return httpx.Response(200, json=audit(({"type": "plc_operation", "alsoKnownAs": [f"at://{handle}"]}, False)))
        assert request.url.params["actor"] == handle
        return httpx.Response(200, json={
            "handle": handle, "did": DID,
            "createdAt": "2025-01-02T03:04:05.000Z", "followersCount": 0,
            "avatar": "https://example.org/avatar.png",
        })

    result = lookup(value, handler)
    assert result.exists is True
    assert result.url == f"https://bsky.app/profile/{handle}"
    assert result.data == {
        "username": value[1:], "handle": handle, "did": DID,
        "created": "2025-01-02T03:04:05.000Z", "followers_count": 0,
        "avatar": "https://example.org/avatar.png",
        "handle_history": [{"handle": handle, "since": "2024-01-02"}],
    }
    assert result.pivots == []


def test_former_handles_from_plc_audit():
    def handler(request):
        if request.url.host == "plc.directory":
            assert request.url.path == f"/{DID}/log/audit"
            return httpx.Response(200, json=audit(
                ({"type": "create", "handle": "ancien-fictif.bsky.social"}, False),
                ({"type": "plc_operation", "alsoKnownAs": ["at://annule-fictif.bsky.social"]}, True),
                ({"type": "plc_operation", "alsoKnownAs": ["at://pandite.example.org"]}, False),
                ({"type": "plc_operation", "alsoKnownAs": ["at://pandite.example.org"]}, False),
                ({"type": "plc_operation", "alsoKnownAs": ["at://pandite-demo.bsky.social"]}, False),
            ))
        return httpx.Response(200, json={"handle": "pandite-demo.bsky.social", "did": DID})

    result = lookup("pandite-demo", handler)
    assert result.data["handle_history"] == [
        {"handle": "ancien-fictif.bsky.social", "since": "2024-01-02"},
        {"handle": "pandite.example.org", "since": "2024-03-02"},
        {"handle": "pandite-demo.bsky.social", "since": "2024-05-02"},
    ]
    assert result.data["former_handles"] == ["ancien-fictif.bsky.social", "pandite.example.org"]
    assert [(p.value, p.strong) for p in result.pivots] == [("ancien-fictif", False)]


@pytest.mark.parametrize("response", [httpx.Response(404, json={"message": "DID not registered"}),
                                      httpx.Response(200, json={"oops": 1})])
def test_plc_failure_keeps_profile(response):
    def handler(request):
        if request.url.host == "plc.directory":
            return response
        return httpx.Response(200, json={"handle": "pandite-demo.bsky.social", "did": DID})

    result = lookup("pandite-demo", handler)
    assert result.exists is True and result.data["plc_error"].startswith("journal PLC")


def test_did_web_skips_plc():
    def handler(request):
        assert request.url.host != "plc.directory"
        return httpx.Response(200, json={"handle": "pandite.example.org", "did": "did:web:pandite.example.org"})

    assert "plc_error" not in lookup("pandite.example.org", handler).data


@pytest.mark.parametrize("status,payload,exists", [
    (400, {"error": "InvalidRequest", "message": "Profile not found"}, False),
    (400, {"error": "InvalidRequest", "message": "Something else"}, None),
    (200, {"handle": "autre.example.org", "did": DID}, None),
    (429, {}, None),
])
def test_tri_state(status, payload, exists):
    assert lookup("panditezzq70851", lambda _: httpx.Response(status, json=payload)).exists is exists


@pytest.mark.live
def test_live_appview():
    found = lookup("@bsky.app")
    assert found.data.get("did", "").startswith("did:")
    assert "bluesky-team.bsky.social" in found.data.get("former_handles", [])
    assert lookup("pandite-zzq-70851").exists is False

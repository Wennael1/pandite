"""Profils dev.to simulés et endpoint public."""
import asyncio

import httpx
import pytest

from app.core.inputs import parse_input
from app.modules import devto


def lookup(value, handler=None):
    async def go():
        transport = httpx.MockTransport(handler) if handler else None
        async with httpx.AsyncClient(transport=transport) as client:
            return (await devto.run(parse_input(value), client))[0]
    return asyncio.run(go())


def test_profile():
    def handler(request):
        assert request.url.host == "dev.to"
        assert request.url.path == "/api/users/by_username"
        assert request.url.params["url"] == "panditezzq"
        return httpx.Response(200, json={
            "type_of": "user", "username": "panditezzq", "name": "Compte fictif",
            "joined_at": "Mar 4, 2022", "profile_image": "https://example.org/avatar.png",
            "summary": "Profil fictif", "github_username": None,
        })

    result = lookup("Panditezzq", handler)
    assert result.exists is True
    assert result.url == "https://dev.to/panditezzq"
    assert result.data == {"username": "panditezzq", "full_name": "Compte fictif", "created": "Mar 4, 2022",
                           "avatar": "https://example.org/avatar.png", "bio": "Profil fictif"}
    assert result.pivots == []


def test_linked_accounts_are_profile_pivots():
    profile = {"type_of": "user", "username": "panditezzq", "github_username": "Panditezzq-gh",
               "twitter_username": "@panditezzq_x"}
    [result] = asyncio.run(_run(lambda _: httpx.Response(200, json=profile)))
    assert [(p.value, p.domain, p.strong, p.profile_link) for p in result.pivots] == [
        ("Panditezzq-gh", "github.com", False, True), ("panditezzq_x", "x.com", False, True)]
    assert devto.linked_pivots({"github_username": "a b/c", "twitter_username": 3}, "panditezzq") == []


async def _run(handler):
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        return await devto.run(parse_input("panditezzq"), client)


@pytest.mark.parametrize("response,exists", [
    (httpx.Response(404, json={"error": "not found", "status": 404}), False),
    (httpx.Response(429), None),
    (httpx.Response(200, json={"type_of": "user", "username": "autre"}), None),
    (httpx.Response(200, text="<html>"), None),
])
def test_tri_state(response, exists):
    assert lookup("panditezzq", lambda _: response).exists is exists


@pytest.mark.live
def test_live_devto():
    found = lookup("thepracticaldev")
    assert found.exists is True and found.data.get("created")
    assert any(p.domain == "x.com" for p in found.pivots)
    assert lookup("panditezzq70851").exists is False

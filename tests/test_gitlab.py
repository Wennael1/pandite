"""Profil GitLab simulé, puis l'API publique."""
import asyncio

import httpx
import pytest

from app.core.inputs import parse_input
from app.core.models import InputType
from app.modules import gitlab


def lookup(value, handler=None):
    async def go():
        transport = httpx.MockTransport(handler) if handler else None
        async with httpx.AsyncClient(transport=transport) as client:
            return (await gitlab.run(parse_input(value, InputType.USERNAME), client))[0]
    return asyncio.run(go())


USER = {"id": 42, "username": "Panditezzq", "public_email": "compte.fictif@example.org", "name": "Compte fictif",
        "state": "active", "avatar_url": "https://secure.gravatar.com/avatar/" + "ab" * 32 + "?s=80&d=identicon",
        "web_url": "https://gitlab.com/Panditezzq"}


def test_profile():
    def handler(request):
        assert request.url.host == "gitlab.com" and request.url.path == "/api/v4/users"
        assert request.url.params["username"] == "panditezzq"
        return httpx.Response(200, json=[USER])

    result = lookup("panditezzq", handler)
    assert result.exists is True and result.url == "https://gitlab.com/Panditezzq"
    assert result.data["gravatar_hash"] == "ab" * 32
    assert result.data["full_name"] == "Compte fictif"
    assert [(p.type, p.value) for p in result.pivots] == [(InputType.EMAIL, "compte.fictif@example.org")]


def test_uploaded_avatar_has_no_gravatar_hash():
    user = {**USER, "public_email": "", "avatar_url": "https://gitlab.com/uploads/-/system/user/avatar/42/a.png"}
    result = lookup("panditezzq", lambda _: httpx.Response(200, json=[user]))
    assert "gravatar_hash" not in result.data and result.pivots == []


@pytest.mark.parametrize("response,exists", [
    (httpx.Response(200, json=[]), False),
    (httpx.Response(200, json=[{"username": "autre"}]), False),
    (httpx.Response(429), None),
    (httpx.Response(403, json={"message": "403 Forbidden"}), None),
    (httpx.Response(200, text="<html>"), None),
])
def test_tri_state(response, exists):
    assert lookup("panditezzq", lambda _: response).exists is exists


@pytest.mark.live
def test_live_gitlab():
    found = lookup("gitlab-bot")
    assert found.exists is True, found.error
    assert found.data.get("full_name")
    assert lookup("panditezzq70851").exists is False

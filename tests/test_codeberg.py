"""Profil Codeberg simulé, puis l'API publique."""
import asyncio

import httpx
import pytest

from app.core.inputs import parse_input
from app.core.models import InputType
from app.modules import codeberg


def lookup(value, handler=None):
    async def go():
        transport = httpx.MockTransport(handler) if handler else None
        async with httpx.AsyncClient(transport=transport) as client:
            return (await codeberg.run(parse_input(value, InputType.USERNAME), client))[0]
    return asyncio.run(go())


def test_profile():
    def handler(request):
        assert request.url.host == "codeberg.org" and request.url.path == "/api/v1/users/panditezzq"
        return httpx.Response(200, json={"id": 7, "login": "Panditezzq", "full_name": "Compte fictif",
                                         "created": "2020-01-02T03:04:05+01:00", "website": "",
                                         "description": "Profil fictif", "email": "panditezzq@noreply.codeberg.org"})

    result = lookup("panditezzq", handler)
    assert result.exists is True and result.url == "https://codeberg.org/Panditezzq"
    assert result.data == {"username": "Panditezzq", "user_id": 7, "full_name": "Compte fictif",
                           "created": "2020-01-02T03:04:05+01:00", "bio": "Profil fictif"}


@pytest.mark.parametrize("response,exists", [
    (httpx.Response(404, json={"message": "user redirect does not exist [name: panditezzq]"}), False),
    (httpx.Response(404, text="<html>"), None),
    (httpx.Response(429), None),
    (httpx.Response(200, json={"login": "autre"}), None),
])
def test_tri_state(response, exists):
    assert lookup("panditezzq", lambda _: response).exists is exists


@pytest.mark.live
def test_live_codeberg():
    found = lookup("forgejo")
    assert found.exists is True, found.error
    assert found.data.get("created")
    assert lookup("panditezzq70851").exists is False

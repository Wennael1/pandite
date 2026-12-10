"""Compte Twitch (ivr.fi) simulé, puis l'API publique."""
import asyncio

import httpx
import pytest

from app.core.inputs import parse_input
from app.core.models import InputType
from app.modules import twitch_ivr


def lookup(value, handler=None):
    async def go():
        transport = httpx.MockTransport(handler) if handler else None
        async with httpx.AsyncClient(transport=transport) as client:
            return (await twitch_ivr.run(parse_input(value, InputType.USERNAME), client))[0]
    return asyncio.run(go())


def test_profile():
    def handler(request):
        assert request.url.host == "api.ivr.fi" and request.url.params["login"] == "panditezzq"
        return httpx.Response(200, json=[{"banned": True, "displayName": "Panditezzq",
                                          "login": "panditezzq", "id": "123", "bio": "", "createdAt": "2015-01-02T03:04:05Z",
                                          "roles": {"isPartner": False, "isAffiliate": True}}])

    result = lookup("Panditezzq", handler)
    assert result.exists is True and result.url == "https://www.twitch.tv/panditezzq"
    assert result.data == {"username": "panditezzq", "display_name": "Panditezzq", "twitch_id": "123",
                           "created": "2015-01-02T03:04:05Z", "banned": True,
                           "affiliate": True}


@pytest.mark.parametrize("response,exists", [
    (httpx.Response(200, json=[]), False),
    (httpx.Response(200, json=[{"login": "autre"}]), False),
    (httpx.Response(429), None),
    (httpx.Response(400, json={"statusCode": 400}), None),
    (httpx.Response(200, text="<html>"), None),
])
def test_tri_state(response, exists):
    assert lookup("panditezzq", lambda _: response).exists is exists


def test_invalid_login_skips_request():
    assert lookup("pan.ditezzq", lambda _: pytest.fail("aucune requête")).exists is False


@pytest.mark.live
def test_live_twitch_ivr():
    found = lookup("xqc")
    assert found.exists is True, found.error
    assert found.data["created"].startswith("2014")
    assert lookup("panditezzq70851").exists is False

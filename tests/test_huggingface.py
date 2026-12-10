"""Profil Hugging Face simulé, puis l'API publique."""
import asyncio

import httpx
import pytest

from app.core.inputs import parse_input
from app.core.models import InputType
from app.modules import huggingface


def lookup(value, handler=None):
    async def go():
        transport = httpx.MockTransport(handler) if handler else None
        async with httpx.AsyncClient(transport=transport) as client:
            return (await huggingface.run(parse_input(value, InputType.USERNAME), client))[0]
    return asyncio.run(go())


PROFILE = {"user": "panditezzq", "type": "user", "fullname": "Compte fictif", "createdAt": "2021-02-03T04:05:06.000Z",
           "details": "", "numModels": 2, "orgs": [{"name": "org-fictive"}, {"bad": 1}]}


def test_profile_with_case_redirect():
    def handler(request):
        if request.url.path == "/api/users/Panditezzq/overview":
            return httpx.Response(307, headers={"Location": "/api/users/panditezzq/overview"})
        assert request.url.path == "/api/users/panditezzq/overview"
        return httpx.Response(200, json=PROFILE)

    result = lookup("Panditezzq", handler)
    assert result.exists is True and result.url == "https://huggingface.co/panditezzq"
    assert result.data == {"username": "panditezzq", "full_name": "Compte fictif",
                           "created": "2021-02-03T04:05:06.000Z", "models": 2, "organizations": ["org-fictive"]}


def test_redirect_elsewhere_is_unknown():
    result = lookup("panditezzq", lambda _: httpx.Response(307, headers={"Location": "/api/users/autre/overview"}))
    assert result.exists is None


@pytest.mark.parametrize("response,exists", [
    (httpx.Response(404, json={"error": "This user does not exist"}), False),
    (httpx.Response(404, text="<html>"), None),
    (httpx.Response(429), None),
    (httpx.Response(200, json={**PROFILE, "type": "org"}), None),
])
def test_tri_state(response, exists):
    assert lookup("panditezzq", lambda _: response).exists is exists


@pytest.mark.live
def test_live_huggingface():
    found = lookup("julien-c")
    assert found.exists is True and found.data["created"].startswith("2019")
    assert lookup("panditezzq70851").exists is False

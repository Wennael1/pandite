"""Profils et dépôts Docker Hub, avec réponses simulées."""
import asyncio

import httpx
import pytest

from app.core.inputs import parse_input
from app.modules import docker_hub


def lookup(value, handler=None):
    async def go():
        transport = httpx.MockTransport(handler) if handler else None
        async with httpx.AsyncClient(transport=transport, follow_redirects=True) as client:
            return (await docker_hub.run(parse_input(value), client))[0]
    return asyncio.run(go())


PROFILE = {"username": "panditezzq", "type": "User", "full_name": "Compte fictif",
           "date_joined": "2022-03-04T05:06:07Z", "location": "", "company": "",
           "profile_url": "https://example.org/panditezzq",
           "gravatar_url": "https://www.gravatar.com/avatar/" + "ab" * 16 + "?s=80&r=g&d=mm"}


@pytest.mark.parametrize("url,expected", [
    ("https://www.gravatar.com/avatar/" + "ab" * 16 + "?s=80&r=g&d=mm", "ab" * 16),
    ("https://gravatar.com/avatar/" + "cd" * 32, "cd" * 32),
    ("", None), (None, None),
    ("https://evil.example.org/avatar/" + "ab" * 16, None),
    ("http://www.gravatar.com/avatar/" + "ab" * 16, None),
    ("https://www.gravatar.com/avatar/xyz", None),
])
def test_gravatar_hash(url, expected):
    assert docker_hub.gravatar_hash(url) == expected


@pytest.mark.parametrize("repos_ok", [True, False])
def test_user_and_repositories(repos_ok):
    def handler(request):
        if request.url.path == "/v2/users/panditezzq/":
            return httpx.Response(200, json=PROFILE)
        assert request.url.path == "/v2/repositories/panditezzq/"
        assert request.url.params["page_size"] == "25"
        if not repos_ok:
            return httpx.Response(403)
        return httpx.Response(200, json={"count": 42, "next": "https://example.org/page2",
                                       "results": [{"name": "outil-fictif"}]})

    result = lookup("Panditezzq", handler)
    assert result.exists is True
    assert result.data["created"] == PROFILE["date_joined"]
    assert result.data["full_name"] == PROFILE["full_name"]
    assert result.data["gravatar_hash"] == "ab" * 16
    assert result.data["website"] == "https://example.org/panditezzq"
    assert "location" not in result.data and "company" not in result.data
    if repos_ok:
        assert result.data["repositories"] == ["outil-fictif"]
        assert result.data["repository_count"] == 42
        assert result.data["repositories_truncated"] is True
    else:
        assert result.data["repositories_error"] == "HTTP 403"


@pytest.mark.parametrize("response,exists", [
    (httpx.Response(308, headers={"Location": "/v2/orgs/panditezzq"}), False),
    (httpx.Response(404, json={"message": "User not found"}), False),
    (httpx.Response(429), None),
    (httpx.Response(200, json={"orgname": "panditezzq"}), None),
])
def test_tri_state(response, exists):
    assert lookup("panditezzq", lambda _: response).exists is exists


@pytest.mark.live
def test_live_docker_hub():
    # Identifiant fourni par l'opérateur du test live.
    import os
    username = os.getenv("PANDITE_LIVE_DOCKER_USER")
    if not username:
        pytest.skip("PANDITE_LIVE_DOCKER_USER requis (profil public de type User)")
    found = lookup(username)
    assert found.exists is True, found.error
    assert found.data.get("created") and "repositories" in found.data
    assert lookup("panditezzq70851").exists is False

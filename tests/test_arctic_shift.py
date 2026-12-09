"""Historique Reddit (Arctic Shift) avec réponses simulées, puis l'API publique."""
import asyncio

import httpx
import pytest

from app.core.inputs import parse_input
from app.modules import arctic_shift


def lookup(value, handler=None):
    async def go():
        transport = httpx.MockTransport(handler) if handler else None
        async with httpx.AsyncClient(transport=transport) as client:
            return (await arctic_shift.run(parse_input(value, "username"), client))[0]
    return asyncio.run(go())


USER = {"author": "Panditezzq", "id": "abc1", "_meta": {
    "earliest_post_at": 1600000000, "earliest_comment_at": 1500000000, "last_post_at": 1700000000,
    "last_comment_at": None, "num_posts": 3, "num_comments": 12, "total_karma": 40}}


@pytest.mark.parametrize("subs_ok", [True, False])
def test_found(subs_ok):
    def handler(request):
        assert request.url.host == "arctic-shift.photon-reddit.com"
        if request.url.path == "/api/users/search":
            assert request.url.params["author"] == "panditezzq"
            return httpx.Response(200, json={"data": [USER]})
        assert request.url.path == "/api/users/interactions/subreddits"
        assert request.url.params["author"] == "Panditezzq"
        if not subs_ok:
            return httpx.Response(200, json={"data": None, "error": "Timeout. Maybe slow down a bit"})
        return httpx.Response(200, json={"data": [{"subreddit": "exemple", "count": 9}, {"bad": 1}]})

    result = lookup("panditezzq", handler)
    assert result.exists is True
    assert result.url == "https://www.reddit.com/user/Panditezzq"
    assert result.data["first_activity"] == "2017-07-14"
    assert result.data["last_activity"] == "2023-11-14"
    assert result.data["num_comments"] == 12
    if subs_ok:
        assert result.data["subreddits"] == ["r/exemple (9)"]
    else:
        assert "Timeout" in result.data["subreddits_error"]


@pytest.mark.parametrize("response,exists", [
    (httpx.Response(200, json={"data": []}), False),
    (httpx.Response(200, json={"data": [{"author": "autre"}]}), False),
    (httpx.Response(422, json={"data": None, "error": "Timeout. Maybe slow down a bit"}), None),
    (httpx.Response(429), None),
    (httpx.Response(200, text="<html>"), None),
])
def test_tri_state(monkeypatch, response, exists):
    monkeypatch.setattr(arctic_shift, "RETRY_DELAY", 0)
    assert lookup("panditezzq", lambda _: response).exists is exists


def test_intermittent_timeout_is_retried(monkeypatch):
    monkeypatch.setattr(arctic_shift, "RETRY_DELAY", 0)
    calls = []

    def handler(request):
        if request.url.path == "/api/users/search":
            calls.append(1)
            if len(calls) == 1:
                return httpx.Response(422, json={"data": None, "error": "Timeout. Maybe slow down a bit"})
            return httpx.Response(200, json={"data": []})
        pytest.fail("pas d'autre requête")

    assert lookup("panditezzq", handler).exists is False and len(calls) == 2


def test_too_short_username():
    assert lookup("ab", lambda _: pytest.fail("aucune requête")).exists is False


@pytest.mark.live
def test_live_arctic_shift():
    found = lookup("spez")
    assert found.exists is True, found.error
    assert found.data["first_activity"].startswith("2005")
    assert lookup("panditezzq70851").exists is False

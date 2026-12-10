"""GitHub par email et XposedOrNot : réponses simulées (hors ligne) + tests réels marqués live."""
import asyncio

import httpx
import pytest

from app.core import store
from app.core.inputs import parse_input
from app.core.sessions import Session, set_current
from app.modules import github_email, xposedornot


@pytest.fixture(autouse=True)
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "pandite.db")


def _client(handler):
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def test_github_login_is_direct_with_strong_pivot():
    def handler(req):
        assert req.url.params["q"] == "author-email:jd@example.com is:public"
        return httpx.Response(200, json={"total_count": 3, "items": [
            {"repository": {"private": False}, "author": {"login": "jdoe"},
             "commit": {"author": {"name": "John Doe"}}}]})

    async def go():
        async with _client(handler) as c:
            return await github_email.run(parse_input("jd@example.com"), c)
    r = asyncio.run(go())[0]
    assert r.exists is True and r.url == "https://github.com/jdoe" and r.data["username"] == "jdoe"
    assert r.pivots[0].value == "jdoe" and r.pivots[0].strong and r.pivots[0].domain == "github.com"


def test_github_cache_is_private_to_the_session_and_token(tmp_path, monkeypatch):
    monkeypatch.setattr("app.core.sessions.DATA_DIR", tmp_path)
    first, other = Session("a" * 43), Session("b" * 43)
    first.set_key("github", "test-A")
    other.set_key("github", "test-B")
    calls = []

    def handler(req):
        auth = req.headers.get("authorization", "anonymous")
        calls.append(auth)
        return httpx.Response(200, json={"total_count": 100, "items": [
            {"repository": {"private": False}, "author": {"login": auth.split()[-1], "id": 321}},
            {"repository": {"private": True}, "author": {"login": "private"}},
            {"repository": {"private": False, "visibility": "internal"}, "author": {"login": "internal"}},
            {"author": {"login": "unknown"}},
        ]})

    async def go():
        async with _client(handler) as c:
            for session, login in [(first, "test-A"), (first, "test-A"), (other, "test-B"),
                                   (None, "anonymous")]:
                set_current(session)
                got = await github_email._search("jd@example.com", c)
                assert got == {"total": 1, "logins": [login], "names": [], "ids": {login: 321}}
            first.set_key("github", None)
            set_current(first)
            assert (await github_email._search("jd@example.com", c))["logins"] == ["anonymous"]

    asyncio.run(go())
    assert calls == ["Bearer test-A", "Bearer test-B", "anonymous", "anonymous"]


def test_github_quota_is_reported_not_raised(monkeypatch):
    async def no_quota(*a):
        return False
    monkeypatch.setattr(store, "take_quota", no_quota)

    async def go():
        async with _client(lambda req: httpx.Response(500)) as c:
            return await github_email.run(parse_input("jd2@example.com"), c)
    r = asyncio.run(go())[0]
    assert r.exists is None and r.status_detail == "quota"


# tests hors ligne de XposedOrNot : tests/test_xposedornot.py


@pytest.mark.live
def test_live_github_and_xon():
    async def go():
        async with httpx.AsyncClient() as c:
            gh = await github_email.run(parse_input("torvalds@linux-foundation.org"), c)
            fake = await github_email.run(parse_input("zq.nobody.8812731.xx@gmail.com"), c)
            xon = await xposedornot.run(parse_input("zq.nobody.8812731.xx@gmail.com"), c)
            return gh, fake, xon
    gh, fake, xon = asyncio.run(go())
    assert gh[0].data["username"] == "torvalds"
    assert fake[0].exists is False and xon[0].exists is False

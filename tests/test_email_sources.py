"""GitHub par email et XposedOrNot : réponses simulées (hors ligne) + tests réels marqués live."""
import asyncio

import httpx
import pytest

from app.core import store
from app.core.inputs import parse_input
from app.modules import github_email, xposedornot


@pytest.fixture(autouse=True)
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "pandite.db")


def _client(handler):
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def test_github_login_is_direct_with_strong_pivot():
    def handler(req):
        assert req.url.params["q"] == "author-email:jd@example.com"
        return httpx.Response(200, json={"total_count": 3, "items": [
            {"author": {"login": "jdoe"}, "commit": {"author": {"name": "John Doe"}}}]})

    async def go():
        async with _client(handler) as c:
            return await github_email.run(parse_input("jd@example.com"), c)
    r = asyncio.run(go())[0]
    assert r.exists is True and r.url == "https://github.com/jdoe" and r.data["username"] == "jdoe"
    assert r.pivots[0].value == "jdoe" and r.pivots[0].strong and r.pivots[0].domain == "github.com"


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

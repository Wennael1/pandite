"""Tests réseau réels : Gravatar (profil public de démonstration) et LastPass."""
import asyncio

import httpx
import pytest

from app.core.inputs import parse_input
from app.modules import gravatar, lastpass

NOBODY = "zz-nobody-8812731@example.com"


def _run(mod, email):
    async def go():
        async with httpx.AsyncClient(follow_redirects=True, timeout=15) as c:
            return await mod.run(parse_input(email), c)
    return asyncio.run(go())[0]


@pytest.mark.live
def test_gravatar_known_profile():
    r = _run(gravatar, "beau@dentedreality.com.au")  # profil public utilisé dans la doc Gravatar
    assert r.exists is True
    assert r.data["display_name"] == "Beau Lebens"
    assert r.url == "https://gravatar.com/beau"
    assert any("linkedin.com" in a for a in r.data["accounts"])


@pytest.mark.live
def test_gravatar_absent():
    r = _run(gravatar, NOBODY)
    assert r.exists is False and len(r.data["md5"]) == 32


@pytest.mark.live
def test_lastpass_existing_and_absent():
    assert _run(lastpass, "admin@lastpass.com").exists is True
    assert _run(lastpass, NOBODY).exists is False


@pytest.mark.parametrize(("answer", "exists", "availability"), [
    ("no", True, "taken"), ("ok", False, "available"), ("unexpected", None, "unknown"),
])
def test_lastpass_availability_offline(answer, exists, availability):
    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(200, text=answer))) as c:
            return await lastpass.run(parse_input(NOBODY), c)

    [result] = asyncio.run(go())
    assert result.exists is exists and result.availability == availability
    assert httpx.URL(result.evidence_url).params["check"] == "avail"

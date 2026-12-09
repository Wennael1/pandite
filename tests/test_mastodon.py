"""WebFinger et profils Mastodon simulés, puis instances publiques."""
import asyncio

import httpx
import pytest

from app.core.inputs import parse_input
from app.modules import mastodon


def lookup(value, handler=None):
    async def go():
        transport = httpx.MockTransport(handler) if handler else None
        async with httpx.AsyncClient(transport=transport) as client:
            return await mastodon.run(parse_input(value), client)
    return asyncio.run(go())


def test_instances_and_verified_links(monkeypatch):
    monkeypatch.setenv("PANDITE_MASTODON_INSTANCES", "social.example.org, absent.example.org, bad:port, SOCIAL.example.org")
    actor = "https://social.example.org/users/panditezzq"

    def handler(request):
        if request.url.host == "absent.example.org":
            return httpx.Response(404)
        if request.url.path == "/.well-known/webfinger":
            assert request.url.params["resource"] == "acct:panditezzq@social.example.org"
            return httpx.Response(200, json={
                "subject": "acct:Panditezzq@social.example.org",
                "links": [{"rel": "self", "type": "application/activity+json", "href": actor}],
            })
        assert request.url.path == "/api/v1/accounts/lookup"
        assert request.url.params["acct"] == "panditezzq"
        return httpx.Response(200, json={
            "uri": actor, "created_at": "2022-01-02T00:00:00.000Z", "id": str(1641098096789 << 16 | 77),
            "fields": [
                {"verified_at": "2022-02-01", "value": '<a rel="nofollow me" href="https://example.org/a">Lien</a>'},
                {"verified_at": None, "value": '<a rel="me" href="https://example.org/b">Lien</a>'},
                {"verified_at": "2022-02-01", "value": '<a rel="other" href="https://example.org/c">Lien</a>'},
            ],
        })

    found, absent = lookup("Panditezzq", handler)
    assert found.exists is True
    assert found.data["created"] == "2022-01-02T00:00:00.000Z"
    assert found.data["created_exact"] == "2022-01-02T04:34:56+00:00"
    assert found.data["verified_links"] == ["https://example.org/a"]
    assert absent.exists is False


@pytest.mark.parametrize("status", [403, 429, 503, 200])
def test_webfinger_unknown(monkeypatch, status):
    monkeypatch.setenv("PANDITE_MASTODON_INSTANCES", "social.example.org")
    [result] = lookup("panditezzq", lambda _: httpx.Response(status, json={"subject": "acct:other@example.org"}))
    assert result.exists is None


def test_profile_failure_preserves_webfinger_evidence(monkeypatch):
    monkeypatch.setenv("PANDITE_MASTODON_INSTANCES", "social.example.org")

    def handler(request):
        if request.url.path == "/.well-known/webfinger":
            return httpx.Response(200, json={
                "subject": "acct:panditezzq@social.example.org",
                "links": [{"rel": "self", "type": "application/activity+json",
                           "href": "https://social.example.org/users/panditezzq"}],
            })
        return httpx.Response(403)

    [result] = lookup("panditezzq", handler)
    assert result.exists is True
    assert "403" in result.data["profile_error"]


@pytest.mark.live
def test_live_mastodon(monkeypatch):
    monkeypatch.setenv("PANDITE_MASTODON_INSTANCES", "mastodon.social")
    [known] = lookup("Mastodon")
    assert known.exists is True and known.data.get("created")
    assert "https://joinmastodon.org" in known.data["verified_links"]
    assert "created_exact" not in known.data  # compte de 2016 : ID séquentiel, pas d'horodatage
    [missing] = lookup("panditezzq70851")
    assert missing.exists is False

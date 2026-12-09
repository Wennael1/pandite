"""Dates d'ID synthétiques et requête GitHub publique."""
import asyncio
from datetime import datetime, timezone

import httpx
import pytest

from app.core import id_dates

EXPECTED = datetime(2024, 1, 2, 3, 4, 5, 678000, tzinfo=timezone.utc)


@pytest.mark.parametrize("lookup,epoch_ms", [
    (id_dates.discord_created_at, 1420070400000),
    (id_dates.x_created_at, 1288834974657),
])
def test_snowflake(lookup, epoch_ms):
    number = ((int(EXPECTED.timestamp() * 1000) - epoch_ms) << 22) | 940
    assert lookup(number) == EXPECTED
    assert lookup(str(number)) == EXPECTED


@pytest.mark.parametrize("value", ["not-an-id", "١٢٣", 12.5, True, 0, -4, 2**64, 2**63 - 1])
def test_invalid_or_future_snowflake(value):
    assert id_dates.discord_created_at(value) is None
    assert id_dates.x_created_at(value) is None


def test_legacy_x_id():
    assert id_dates.x_created_at("12345678901") is None


def github_lookup(value, handler=None):
    async def go():
        transport = httpx.MockTransport(handler) if handler else None
        async with httpx.AsyncClient(transport=transport) as client:
            return await id_dates.github_created_at(value, client)
    return asyncio.run(go())


def test_github_reads_public_date():
    def handler(request):
        assert request.url.host == "api.github.com"
        assert request.url.path == "/user/970854321"
        return httpx.Response(200, json={"id": 970854321, "created_at": "2024-01-02T03:04:05.678Z"})

    assert github_lookup("970854321", handler) == EXPECTED


@pytest.mark.parametrize("response", [
    httpx.Response(404),
    httpx.Response(429),
    httpx.Response(200, json={"id": 970854322, "created_at": "2024-01-02T03:04:05Z"}),
    httpx.Response(200, json={"id": 970854321, "created_at": "wrong"}),
])
def test_github_no_date(response):
    assert github_lookup(970854321, lambda _: response) is None


@pytest.mark.live
def test_live_github():
    assert github_lookup(9919) is not None  # organisation GitHub
    assert github_lookup(9007199254740991) is None


def test_runner_attaches_creation_dates_without_using_legacy_ids():
    from app.core.inputs import parse_input
    from app.core.models import InputType, Result
    from app.core.registry import ModuleSpec
    from app.core.runner import run_module

    hits = []

    async def profiles(query, client):
        number = (int(EXPECTED.timestamp() * 1000) - id_dates.X_EPOCH_MS) << 22
        return [
            Result(module="demo", platform="X", domain="x.com", exists=True, data={"user_id": str(number)}),
            Result(module="demo", platform="X", domain="x.com", exists=True, data={"user_id": "1234"}),
            Result(module="demo", platform="GitHub", domain="github.com", exists=True, data={"user_id": "42"}),
            Result(module="demo", platform="GitHub", domain="github.com", exists=True, data={
                "user_id": "43", "created_at": "2023-02-01T04:05:06Z",
            }),
        ]

    def handler(request):
        hits.append(request.url.path)
        return httpx.Response(200, json={"id": 42, "created_at": "2024-01-02T03:04:05Z"})

    async def go():
        spec = ModuleSpec("demo", frozenset({InputType.USERNAME}), profiles)
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await run_module(spec, parse_input("@fiction"), client)

    assert [r.created_at for r in asyncio.run(go())] == ["2024-01-02", None, "2024-01-02", "2023-02-01"]
    assert hits == ["/user/42"]


def test_mastodon_snowflake():
    number = (int(EXPECTED.timestamp() * 1000) << 16) | 940
    assert id_dates.mastodon_created_at(str(number)) == EXPECTED
    # ID séquentiel d'avant la migration Snowflake
    assert id_dates.mastodon_created_at("13179") is None
    assert id_dates.mastodon_created_at("abc") is None

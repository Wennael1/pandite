"""Retry-After sur 429 et distinction quota / anti-robot / panne (hors ligne)."""
import asyncio
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime

import httpx
import pytest

from app.core import http as http_mod
from app.core.http import get_with_retry, retry_after_seconds
from app.core.status import classify_error, classify_http


def test_retry_after_parsing():
    assert retry_after_seconds("3") == 3.0
    assert retry_after_seconds(None) is None and retry_after_seconds("bientôt") is None
    later = datetime(2030, 1, 1, 12, 0, 5, tzinfo=timezone.utc)
    now = datetime(2030, 1, 1, 12, 0, 0, tzinfo=timezone.utc).timestamp()
    assert retry_after_seconds(format_datetime(later, usegmt=True), now=now) == pytest.approx(5)
    assert retry_after_seconds(format_datetime(later - timedelta(hours=1), usegmt=True), now=now) == 0


def _client(responses):
    calls = []

    def handler(request):
        calls.append(request)
        return responses[min(len(calls), len(responses)) - 1]

    return httpx.AsyncClient(transport=httpx.MockTransport(handler)), calls


def test_429_with_short_retry_after_waits_then_retries(monkeypatch):
    slept = []

    async def fake_sleep(delay):
        slept.append(delay)

    monkeypatch.setattr(http_mod.asyncio, "sleep", fake_sleep)

    async def go():
        client, calls = _client([httpx.Response(429, headers={"Retry-After": "2"}), httpx.Response(200, text="ok")])
        async with client:
            r = await get_with_retry(client, "https://api.example.invalid/x")
        return r, calls

    r, calls = asyncio.run(go())
    assert r.status_code == 200 and len(calls) == 2 and slept == [2.0]


def test_429_with_long_or_missing_retry_after_is_not_retried(monkeypatch):
    async def no_sleep(delay):
        raise AssertionError("aucune attente attendue")

    monkeypatch.setattr(http_mod.asyncio, "sleep", no_sleep)

    async def go(headers):
        client, calls = _client([httpx.Response(429, headers=headers), httpx.Response(200)])
        async with client:
            r = await get_with_retry(client, "https://api.example.invalid/x")
        return r.status_code, len(calls)

    assert asyncio.run(go({"Retry-After": "3600"})) == (429, 1)
    assert asyncio.run(go({})) == (429, 1)


def test_5xx_retried_once():
    async def go():
        client, calls = _client([httpx.Response(502), httpx.Response(502)])
        async with client:
            r = await get_with_retry(client, "https://api.example.invalid/x")
        return r.status_code, len(calls)

    assert asyncio.run(go()) == (502, 2)


@pytest.mark.parametrize("status,body,cause", [
    (429, "", "quota"), (503, "", "outage"), (500, "", "outage"), (403, "", "blocked"),
    (200, "<title>Just a moment...</title>", "blocked"), (200, "<div class='g-recaptcha'>captcha</div>", "blocked"),
    (200, "<html>profil</html>", None), (404, "", None), (None, "", None),
])
def test_classify_http(status, body, cause):
    assert classify_http(status, body) == cause


@pytest.mark.parametrize("error,cause", [
    ("HTTP 503", "outage"), ("502 Bad Gateway", "outage"), ("Service Unavailable", "outage"),
    ("HTTP 429", "quota"), ("captcha", "blocked"),
])
def test_classify_error_distinguishes_outage(error, cause):
    assert classify_error(error) == cause

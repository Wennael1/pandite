"""Contexte d'une photo (météo Open-Meteo) : réponses simulées, plus un test live."""
import asyncio
from datetime import datetime, timezone

import httpx
import pytest

from app.core import imint_context, store

HOURS = [f"2024-06-21T{h:02d}:00" for h in range(24)]
ARCHIVE = {"latitude": 48.89279, "longitude": 2.2920206, "elevation": 36.0, "hourly": {
    "time": HOURS, "temperature_2m": [15.0 + h * 0.5 for h in range(24)],
    "relative_humidity_2m": [80] * 24, "precipitation": [0.1] * 12 + [0.0] * 12, "snowfall": [0.0] * 24,
    "weather_code": [61] * 12 + [2] * 12, "cloud_cover": [100] * 24, "wind_speed_10m": [9.0] * 24,
    "wind_direction_10m": [275] * 24}}


@pytest.fixture(autouse=True)
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "pandite.db")


def mock(handler):
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def run(coro):
    return asyncio.run(coro)


def test_weather_picks_nearest_hour_and_summarises_day():
    seen = []

    def handler(req):
        seen.append(req.url)
        return httpx.Response(200, json=ARCHIVE)

    async def go():
        async with mock(handler) as c:
            when = datetime(2024, 6, 21, 13, 40, tzinfo=timezone.utc)  # arrondi à 14:00
            return await imint_context.weather(48.8584, 2.2945, when, c), await imint_context.weather(48.8584, 2.2945, when, c)
    w, again = run(go())
    assert len(seen) == 1  # deuxième appel servi par le cache
    q = seen[0].params
    assert q["start_date"] == q["end_date"] == "2024-06-21" and q["timezone"] == "GMT" and "weather_code" in q["hourly"]
    assert w["hour_utc"] == "2024-06-21T14:00Z" and w["temperature_c"] == 22.0 and w["weather"] == "partiellement nuageux"
    assert w["day_utc"] == {"date": "2024-06-21", "tmin_c": 15.0, "tmax_c": 26.5, "precipitation_mm": 1.2}
    assert "Indice" in w["note"] and again == w


def test_weather_api_error_and_pending_data():
    def bad(req):
        return httpx.Response(400, json={"error": True, "reason": "Latitude must be in range of -90 to 90°."})

    def pending(req):
        data = {**ARCHIVE, "hourly": {**ARCHIVE["hourly"], "temperature_2m": [None] * 24}}
        return httpx.Response(200, json=data)

    async def go(h):
        async with mock(h) as c:
            return await imint_context.weather(10, 2, datetime(2024, 6, 21, 12, tzinfo=timezone.utc), c)
    assert "Latitude" in run(go(bad))["error"]
    assert "pas encore disponibles" in run(go(pending))["error"]


def test_weather_refuses_future_and_naive_dates():
    async def go(when):
        async with mock(lambda r: httpx.Response(500)) as c:
            return await imint_context.weather(1, 2, when, c)
    with pytest.raises(ValueError):
        run(go(datetime(2999, 1, 1, tzinfo=timezone.utc)))
    with pytest.raises(ValueError):
        run(go(datetime(2024, 1, 1)))


def test_weather_endpoint_requires_terms(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from app.main import app
    monkeypatch.setattr("app.core.sessions.DATA_DIR", tmp_path)
    calls = []

    async def fake(lat, lon, when, client):
        calls.append((lat, lon, when))
        return {"weather": "couvert"}
    monkeypatch.setattr(imint_context, "weather", fake)
    body = {"lat": 48.85, "lon": 2.35, "when": "2024-06-21T13:51", "offset": "+02:00"}
    with TestClient(app) as c:
        assert c.post("/api/image/weather", json=body).status_code == 403 and not calls
        c.post("/api/terms")
        r = c.post("/api/image/weather", json=body)
        assert r.json() == {"weather": "couvert"} and calls[0][2].utcoffset().total_seconds() == 7200
        assert c.post("/api/image/weather", json={**body, "offset": ""}).status_code == 422


@pytest.mark.live
def test_weather_live():
    async def go():
        async with httpx.AsyncClient() as c:
            return await imint_context.weather(48.8584, 2.2945, datetime(2024, 6, 21, 14, tzinfo=timezone.utc), c)
    w = run(go())
    assert w["hour_utc"] == "2024-06-21T14:00Z" and isinstance(w["temperature_c"], float) and w["weather"]

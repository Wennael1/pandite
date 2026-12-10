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


WIKI = {"batchcomplete": True, "query": {"geosearch": [
    {"pageid": 111, "ns": 0, "title": "Place inventée", "lat": 48.85834, "lon": 2.29445, "dist": 7.6, "primary": True}]}}
COMMONS = {"batchcomplete": True, "query": {"pages": [
    {"pageid": 2, "ns": 6, "title": "File:Deux.jpg", "index": 1, "imageinfo": [{
        "thumburl": "https://upload.wikimedia.org/thumb/deux.jpg", "url": "https://upload.wikimedia.org/deux.jpg",
        "descriptionurl": "https://commons.wikimedia.org/wiki/File:Deux.jpg"}],
     "coordinates": [{"lat": 48.8584, "lon": 2.2945, "primary": True, "globe": "earth"}]},
    {"pageid": 1, "ns": 6, "title": "File:Un.jpg", "index": 0, "imageinfo": [{
        "thumburl": "javascript:alert(1)", "descriptionurl": "https://commons.wikimedia.org/wiki/File:Un.jpg"}]},
    {"pageid": 3, "ns": 6, "title": "File:Ailleurs.jpg", "index": 2, "imageinfo": [{
        "descriptionurl": "https://ailleurs.example/File:Ailleurs.jpg"}]},
]}}


def test_nearby_articles_and_photos(monkeypatch):
    monkeypatch.setenv("PANDITE_CONTACT", "https://example.invalid/contact")
    seen = []

    def handler(req):
        seen.append(req.url)
        assert req.headers["user-agent"].endswith("(+https://example.invalid/contact)")
        return httpx.Response(200, json=WIKI if "wikipedia" in req.url.host else COMMONS)

    async def go():
        async with mock(handler) as c:
            return await imint_context.nearby(48.8584, 2.2945, c, radius=50_000, lang="xx")
    r = run(go())
    wiki, commons = seen
    assert wiki.host == "fr.wikipedia.org" and wiki.params["gsradius"] == "10000" and wiki.params["gscoord"] == "48.8584|2.2945"
    assert commons.params["ggsnamespace"] == "6" and commons.params["generator"] == "geosearch"
    assert r["articles"] == [{"title": "Place inventée", "distance_m": 8, "lat": 48.85834, "lon": 2.29445,
                              "url": "https://fr.wikipedia.org/?curid=111"}]
    assert [p["title"] for p in r["photos"]] == ["Un.jpg", "Deux.jpg"]  # ordre de distance, lien hors Commons écarté
    assert r["photos"][0]["thumb"] is None and r["photos"][1]["thumb"].startswith("https://")


def test_nearby_commons_busy_is_reported(monkeypatch):
    monkeypatch.setenv("PANDITE_CONTACT", "contact@example.invalid")
    def handler(req):
        if "wikipedia" in req.url.host:
            return httpx.Response(200, json=WIKI)
        return httpx.Response(200, json={"error": {"code": "cirrussearch-too-busy-error", "info": "busy"}})

    async def go():
        async with mock(handler) as c:
            return await imint_context.nearby(1, 2, c)
    r = run(go())
    assert r["articles"] and r["photos"] == [] and "réessayez" in r["photos_error"]


def test_nearby_endpoint_requires_terms(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from app.main import app
    monkeypatch.setattr("app.core.sessions.DATA_DIR", tmp_path)

    async def fake(lat, lon, client, radius, lang):
        return {"radius_m": radius, "lang": lang}
    monkeypatch.setattr(imint_context, "nearby", fake)
    with TestClient(app) as c:
        assert c.post("/api/image/nearby", json={"lat": 1, "lon": 2}).status_code == 403
        c.post("/api/terms")
        assert c.post("/api/image/nearby", json={"lat": 1, "lon": 2, "radius": 500, "lang": "en"}).json() == \
            {"radius_m": 500, "lang": "en"}
        assert c.post("/api/image/nearby", json={"lat": 1, "lon": 2, "lang": "de"}).status_code == 422


def test_nearby_endpoint_uses_session_contact(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from app.main import app

    monkeypatch.setattr("app.core.sessions.DATA_DIR", tmp_path)
    monkeypatch.delenv("PANDITE_CONTACT", raising=False)
    seen = []

    def handler(req):
        seen.append((req.url.host, req.headers["user-agent"]))
        return httpx.Response(200, json={"query": {}})

    monkeypatch.setattr(imint_context, "wikimedia_client", lambda: mock(handler))
    with TestClient(app) as c:
        c.post("/api/terms")
        query = {"lat": 1, "lon": 2}
        missing = c.post("/api/image/nearby", json=query).json()
        assert missing["action"] == "login_required" and missing["url"] == "/comptes#wikimedia"
        assert seen == []
        monkeypatch.setenv("PANDITE_CONTACT", "operateur@example.invalid")
        c.put("/api/account/wikimedia", json={"value": "contact@example.invalid"})
        result = c.post("/api/image/nearby", json=query).json()
        assert result["articles"] == result["photos"] == []
        assert seen == [
            (host, f"{imint_context.PANDITE_UA} (+contact@example.invalid)")
            for host in ("fr.wikipedia.org", "commons.wikimedia.org")
        ]


@pytest.mark.live
def test_nearby_live():
    if imint_context.wikimedia.headers() is None:
        pytest.skip("PANDITE_CONTACT requis")
    async def go():
        return await imint_context.nearby(48.8584, 2.2945, radius=500)
    r = run(go())
    assert any("Eiffel" in a["title"] for a in r["articles"])
    assert r["photos"] or "réessayez" in r.get("photos_error", "")

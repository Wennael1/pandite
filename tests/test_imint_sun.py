"""Position du soleil (calcul local) et heure de prise de vue lue dans l'EXIF."""
import asyncio
import io
from datetime import datetime, timezone

import pytest
from PIL import Image

from app.core import imint, imint_sun, store


@pytest.fixture(autouse=True)
def no_network(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "pandite.db")

    async def fake_geocode(lat, lon, client):
        return None
    monkeypatch.setattr(imint, "reverse_geocode", fake_geocode)


def test_solar_noon_at_solstice():
    # midi solaire à Paris le 21 juin 2024 vers 11 h 51 UTC : élévation = 90 - 48,86 + 23,44 ≈ 64,6°, plein sud
    p = imint_sun.sun_position(48.8566, 2.3522, datetime(2024, 6, 21, 11, 51, 30, tzinfo=timezone.utc))
    assert p["elevation"] == pytest.approx(64.6, abs=0.3) and p["azimuth"] == pytest.approx(180, abs=3)
    assert p["compass"] == "S" and p["shadow_compass"] == "N" and p["daylight"]
    assert p["shadow_ratio"] == pytest.approx(0.47, abs=0.02)


def test_southern_hemisphere_and_night():
    noon = imint_sun.sun_position(-33.87, 151.21, datetime(2024, 12, 21, 1, 55, tzinfo=timezone.utc))
    assert noon["azimuth"] < 20 or noon["azimuth"] > 340  # soleil au nord à midi en Australie
    night = imint_sun.sun_position(48.85, 2.35, datetime(2024, 1, 1, 0, 0, tzinfo=timezone.utc))
    assert night["elevation"] < -40 and not night["daylight"] and "shadow_ratio" not in night


def test_morning_sun_is_east_and_course_is_daytime_only():
    p = imint_sun.sun_position(48.85, 2.35, datetime(2024, 3, 20, 7, 0, tzinfo=timezone.utc))
    assert 80 < p["azimuth"] < 120
    course = imint_sun.day_course(48.85, 2.35, imint_sun.parse_when("2024-03-20T12:00", "+01:00"))
    assert course and all(r["elevation"] > -1 for r in course) and course[0]["local"] >= "06:00"


def test_naive_time_and_bad_input_rejected():
    with pytest.raises(ValueError):
        imint_sun.sun_position(48.8, 2.3, datetime(2024, 1, 1))
    with pytest.raises(ValueError):
        imint_sun.parse_when("hier midi")
    assert imint_sun.parse_when("2024:06:21 13:51:00", "+02:00").utcoffset().total_seconds() == 7200


def jpeg(exif_tags: dict, gps_tags: dict | None = None) -> bytes:
    exif = Image.Exif()
    sub = exif.get_ifd(0x8769)
    for k, v in exif_tags.items():
        sub[k] = v
    if gps_tags:
        g = exif.get_ifd(0x8825)
        for k, v in gps_tags.items():
            g[k] = v
    buf = io.BytesIO()
    Image.new("RGB", (16, 16)).save(buf, "JPEG", exif=exif)
    return buf.getvalue()


GPS = {1: "N", 2: (48.0, 51.0, 24.0), 3: "E", 4: (2.0, 21.0, 8.0)}


def test_analysis_with_exif_offset_computes_sun():
    d = asyncio.run(imint.analyze(jpeg({0x9003: "2024:06:21 13:51:30", 0x9011: "+02:00"}, GPS), None))
    assert d["capture"] == {"local": "2024:06:21 13:51:30", "offset": "+02:00", "utc": "2024-06-21T11:51:30Z",
                            "source": "heure EXIF + fuseau EXIF"}
    assert d["sun"]["elevation"] == pytest.approx(64.6, abs=0.3) and d["sun"]["course"]


def test_analysis_with_gps_time_only():
    gps = {**GPS, 29: "2024:06:21", 7: (11.0, 51.0, 30.0)}
    d = asyncio.run(imint.analyze(jpeg({0x9003: "2024:06:21 13:51:30"}, gps), None))
    assert d["gps"]["utc"] == "2024-06-21T11:51:30Z" and d["capture"]["source"] == "heure GPS (UTC)"
    assert d["sun"]["compass"] == "S"


def test_no_timezone_no_sun():
    d = asyncio.run(imint.analyze(jpeg({0x9003: "2024:06:21 13:51:30"}, GPS), None))
    assert d["capture"] == {"local": "2024:06:21 13:51:30"} and "sun" not in d


def test_sun_endpoint(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from app.main import app
    monkeypatch.setattr("app.core.sessions.DATA_DIR", tmp_path)
    body = {"lat": 48.8566, "lon": 2.3522, "when": "2024-06-21T13:51", "offset": "+02:00"}
    with TestClient(app) as c:
        assert c.post("/api/image/sun", json=body).status_code == 403
        assert c.post("/api/terms").status_code == 200
        r = c.post("/api/image/sun", json=body)
        assert r.status_code == 200 and r.json()["compass"] == "S"
        assert c.post("/api/image/sun", json={**body, "offset": None}).status_code == 422  # fuseau requis
        assert c.post("/api/image/sun", json={**body, "lat": 95}).status_code == 422

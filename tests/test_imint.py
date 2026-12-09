"""IMINT : EXIF, GPS, empreinte, API d'envoi (hors ligne : géocodage simulé)."""
import asyncio
import base64
import io

import pytest
from PIL import Image

from app.core import imint, store


def jpeg_with_gps(lat=(48, 51, 30.0), lon=(2, 17, 40.0)):
    img = Image.new("RGB", (64, 48), (120, 60, 30))
    exif = Image.Exif()
    exif[0x010F] = "Apple"          # Make
    exif[0x0110] = "iPhone 13"      # Model
    exif[0x0131] = "17.1"           # Software
    gps = exif.get_ifd(0x8825)
    gps[1], gps[2], gps[3], gps[4] = "N", lat, "E", lon
    buf = io.BytesIO()
    img.save(buf, "JPEG", exif=exif)
    return buf.getvalue()


@pytest.fixture(autouse=True)
def no_network(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "pandite.db")

    async def fake_geocode(lat, lon, client):
        return "Paris, France"
    monkeypatch.setattr(imint, "reverse_geocode", fake_geocode)


def test_exif_and_gps_read():
    d = asyncio.run(imint.analyze(jpeg_with_gps(), None))
    assert d["exif"]["Make"] == "Apple" and d["exif"]["Model"] == "iPhone 13"
    assert d["gps"]["lat"] == pytest.approx(48.858333, abs=1e-5) and d["gps"]["lon"] == pytest.approx(2.294444, abs=1e-5)
    assert d["gps"]["address"] == "Paris, France" and "openstreetmap" in d["gps"]["maps"]
    assert len(d["dhash"]) == 16


def test_stripped_image_note_and_bad_file():
    buf = io.BytesIO()
    Image.new("RGB", (10, 10)).save(buf, "PNG")
    d = asyncio.run(imint.analyze(buf.getvalue(), None))
    assert d["gps"] is None and any("EXIF" in n for n in d["notes"])
    with pytest.raises(ValueError):
        asyncio.run(imint.analyze(b"pas une image", None))


def test_dhash_close_for_resized_copy():
    img = Image.new("RGB", (200, 200))
    for x in range(200):
        for y in range(200):
            img.putpixel((x, y), (x, y, (x * y) % 255))
    small = img.resize((120, 120))
    distance = bin(int(imint.dhash(img), 16) ^ int(imint.dhash(small), 16)).count("1")
    assert distance <= 6


def test_map_links_include_esri_wayback():
    links = imint.map_links(48.858333, 2.294444)
    assert links["esri_wayback"] == "https://livingatlas.arcgis.com/wayback/#mapCenter=2.294444%2C48.858333%2C17&mode=explore"


def test_reverse_links_are_encoded():
    links = imint.reverse_search_links("https://ex.com/a b.jpg?x=1")
    assert links["tineye"] == "https://tineye.com/search?url=https%3A%2F%2Fex.com%2Fa%20b.jpg%3Fx%3D1"


def test_remote_image_preview_uses_downloaded_bytes():
    result = asyncio.run(imint.analyze(jpeg_with_gps(), None, source_url="https://example.com/image.jpg"))
    header, preview = result["preview"].split(",", 1)
    assert header == "data:image/png;base64"
    with Image.open(io.BytesIO(base64.b64decode(preview))) as img:
        assert img.size == (64, 48) and not img.getexif()


def test_upload_endpoint(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from app.main import app
    monkeypatch.setattr("app.core.sessions.DATA_DIR", tmp_path)
    with TestClient(app) as c:
        assert c.post("/api/image", data={"url": "https://ex.com/a.jpg"}).status_code == 403  # conditions
        assert c.post("/api/terms").status_code == 200
        r = c.post("/api/image", files={"file": ("p.jpg", jpeg_with_gps(), "image/jpeg")})
        assert r.status_code == 200 and r.json()["gps"]["address"] == "Paris, France"
        assert c.post("/api/image", data={"url": "ftp://x"}).status_code == 422


def test_fetch_image_refuses_private_addresses():
    from app.core.imint import fetch_image

    for url in ("http://127.0.0.1:8765/static/style.css", "http://192.168.1.1/a.jpg", "http://169.254.169.254/latest",
                "file:///etc/passwd"):
        with pytest.raises(ValueError):
            asyncio.run(fetch_image(url))


def test_image_page_file_picker_is_keyboard_reachable():
    import re
    from pathlib import Path
    html = (Path(__file__).resolve().parents[1] / "app/static/image.html").read_text(encoding="utf-8")
    tag = re.search(r'<input[^>]*id="img-file"[^>]*>', html).group(0)
    assert " hidden" not in tag and "sr-only" in tag  # masqué visuellement, pas retiré de l'ordre de tabulation
    assert 'for="img-file"' in html and 'id="img-extra"' in html

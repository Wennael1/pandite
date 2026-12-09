"""Indices de retouche (ELA, quantification JPEG, vignette EXIF) : images générées avec Pillow."""
import asyncio
import base64
import io
import random
import struct

import pytest
from PIL import Image, ImageStat

from app.core import imint, imint_forensics, store


@pytest.fixture(autouse=True)
def no_network(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "pandite.db")

    async def fake_geocode(lat, lon, client):
        return None
    monkeypatch.setattr(imint, "reverse_geocode", fake_geocode)


def gradient(w=256, h=192):
    img = Image.new("RGB", (w, h))
    img.putdata([(x % 256, y % 256, (x + y) % 256) for y in range(h) for x in range(w)])
    return img


def jpeg_bytes(img, **kw):
    buf = io.BytesIO()
    img.save(buf, "JPEG", **kw)
    return buf.getvalue()


def decode(data_url):
    return Image.open(io.BytesIO(base64.b64decode(data_url.split(",", 1)[1])))


def test_ela_pasted_patch_stands_out():
    base = Image.open(io.BytesIO(jpeg_bytes(gradient(), quality=70)))
    base.load()
    rnd = random.Random(1)
    patch = Image.new("RGB", (64, 64))
    patch.putdata([tuple(rnd.randrange(256) for _ in range(3)) for _ in range(64 * 64)])
    edited = base.copy()
    edited.paste(patch, (128, 64))
    edited.format = "JPEG"
    e = imint_forensics.ela(edited)
    assert e["jpeg_source"] and e["max_error"] > 0 and "Indice" in e["note"]
    ela_img = decode(e["image"]).convert("L")
    inside = ImageStat.Stat(ela_img.crop((136, 72, 184, 120))).mean[0]
    outside = ImageStat.Stat(ela_img.crop((8, 8, 56, 56))).mean[0]
    assert inside > outside * 2


def test_quantization_standard_tables_and_quality():
    img = Image.open(io.BytesIO(jpeg_bytes(gradient(), quality=75)))
    q = imint_forensics.quantization(img)
    assert q["estimated_quality"] == 75 and q["standard"] is True and q["tables"] == 2
    custom = Image.open(io.BytesIO(jpeg_bytes(gradient(), qtables=[[3] * 64, [7] * 64])))
    qc = imint_forensics.quantization(custom)
    assert qc["standard"] is False and "non standard" in qc["note"]
    png = io.BytesIO()
    gradient().save(png, "PNG")
    assert imint_forensics.quantization(Image.open(png)) is None


def exif_with_thumbnail(thumb: Image.Image) -> bytes:
    """TIFF minimal : IFD0 vide -> IFD1 (JPEGInterchangeFormat / Length) -> vignette JPEG."""
    tj = jpeg_bytes(thumb, quality=80)
    ifd0 = struct.pack("<H", 0) + struct.pack("<I", 14)          # 0 entrée, IFD1 à l'offset 14
    ifd1_off = 14
    thumb_off = ifd1_off + 2 + 2 * 12 + 4
    ifd1 = struct.pack("<H", 2)
    ifd1 += struct.pack("<HHII", 0x0201, 4, 1, thumb_off) + struct.pack("<HHII", 0x0202, 4, 1, len(tj))
    ifd1 += struct.pack("<I", 0)
    return b"Exif\x00\x00" + b"II*\x00" + struct.pack("<I", 8) + ifd0 + ifd1 + tj


def test_exif_thumbnail_matches_or_differs():
    main = gradient()
    same = Image.open(io.BytesIO(jpeg_bytes(main, exif=exif_with_thumbnail(main.resize((160, 120))))))
    t = imint_forensics.exif_thumbnail(same)
    assert t["readable"] and t["differs"] is False and t["width"] == 160
    other = main.transpose(Image.Transpose.FLIP_LEFT_RIGHT).crop((0, 0, 100, 100)).resize((120, 120))
    diff = Image.open(io.BytesIO(jpeg_bytes(main, exif=exif_with_thumbnail(other))))
    t2 = imint_forensics.exif_thumbnail(diff)
    assert t2["differs"] is True and t2["ratio_differs"] is True and "Indice" in t2["note"]
    assert imint_forensics.exif_thumbnail(Image.open(io.BytesIO(jpeg_bytes(main)))) is None


def test_analysis_includes_forensics_hints():
    d = asyncio.run(imint.analyze(jpeg_bytes(gradient(), quality=90), None))
    f = d["forensics"]
    assert f["ela"]["image"].startswith("data:image/png;base64,") and f["quantization"]["estimated_quality"] == 90
    assert f["thumbnail"] is None and "Indice" in f["note"]


def test_huge_image_skips_ela(monkeypatch):
    monkeypatch.setattr(imint_forensics, "ELA_MAX_PIXELS", 100)
    assert imint_forensics.analyze(gradient())["ela"] is None

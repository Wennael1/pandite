"""Indices de retouche calculés localement : ELA, tables de quantification JPEG, vignette EXIF.

Ce sont des INDICES, jamais un verdict : une simple recompression (réseau social, messagerie), un redimensionnement
ou un export depuis un logiciel suffisent à produire les mêmes signes qu'un montage. Ils servent à orienter
l'examen à l'œil, pas à conclure.
"""
from __future__ import annotations

import base64
import io

from PIL import ExifTags, Image, ImageChops, ImageOps

ELA_QUALITY = 90
ELA_MAX_SIDE = 640
ELA_MAX_PIXELS = 30_000_000  # au-delà, pas d'ELA (mémoire)

# tables de référence de la norme JPEG (annexe K), ordre naturel, qualité 50 (libjpeg / IJG)
STD_LUMA = [16, 11, 10, 16, 24, 40, 51, 61, 12, 12, 14, 19, 26, 58, 60, 55, 14, 13, 16, 24, 40, 57, 69, 56,
            14, 17, 22, 29, 51, 87, 80, 62, 18, 22, 37, 56, 68, 109, 103, 77, 24, 35, 55, 64, 81, 104, 113, 92,
            49, 64, 78, 87, 103, 121, 120, 101, 72, 92, 95, 98, 112, 100, 103, 99]
STD_CHROMA = [17, 18, 24, 47, 99, 99, 99, 99, 18, 21, 26, 66, 99, 99, 99, 99, 24, 26, 56, 99, 99, 99, 99, 99,
              47, 66, 99, 99, 99, 99, 99, 99] + [99] * 32

NOTE = ("Indice seulement : une recompression, un redimensionnement ou un export logiciel produisent les mêmes "
        "signes qu'une retouche. À confirmer à l'œil et par d'autres sources.")


def _png_data_url(img: Image.Image) -> str:
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def ela(img: Image.Image, quality: int = ELA_QUALITY) -> dict | None:
    """Analyse du niveau d'erreur : on recompresse en JPEG et on amplifie l'écart. Les zones collées ou retouchées
    APRÈS la dernière compression ressortent parfois plus claires que le reste ; les bords nets et le texte aussi.
    Calculée en pleine résolution (un redimensionnement effacerait la grille 8×8 du JPEG), puis réduite pour l'affichage."""
    if img.width * img.height > ELA_MAX_PIXELS:
        return None
    rgb = img.convert("RGB")
    buf = io.BytesIO()
    rgb.save(buf, "JPEG", quality=quality)
    re = Image.open(io.BytesIO(buf.getvalue()))
    diff = ImageChops.difference(rgb, re)
    peak = max(hi for _, hi in diff.getextrema()) or 1
    scale = 255.0 / peak
    amplified = diff.point(lambda v: min(255, int(v * scale)))
    hist = diff.convert("L").histogram()
    total = sum(hist) or 1
    mean = sum(i * n for i, n in enumerate(hist)) / total
    orientation = img.getexif().get(0x0112)
    if orientation in (2, 3, 4, 5, 6, 7, 8):  # même orientation que l'aperçu
        amplified.getexif()[0x0112] = orientation
        amplified = ImageOps.exif_transpose(amplified)
    amplified.thumbnail((ELA_MAX_SIDE, ELA_MAX_SIDE))
    return {"image": _png_data_url(amplified), "quality": quality, "max_error": peak, "mean_error": round(mean, 2),
            "jpeg_source": img.format == "JPEG",
            "note": ("Zones nettement plus claires que des zones voisines de même texture = à examiner ; "
                     "une image uniformément sombre a sans doute été recompressée plusieurs fois. " + NOTE)}


def _ijg_table(base: list[int], q: int) -> list[int]:
    scale = 5000 // q if q < 50 else 200 - 2 * q
    return [min(255, max(1, (b * scale + 50) // 100)) for b in base]


def _estimate(table: list[int], base: list[int]) -> tuple[int, int]:
    """Qualité IJG la plus proche (1-100) et écart total avec la table standard correspondante."""
    best = min(range(1, 101), key=lambda q: sum(abs(a - b) for a, b in zip(table, _ijg_table(base, q))))
    return best, sum(abs(a - b) for a, b in zip(table, _ijg_table(base, best)))


def quantization(img: Image.Image) -> dict | None:
    """Tables de quantification du JPEG : qualité estimée et conformité aux tables standard de libjpeg.
    Une table non standard désigne souvent un appareil ou un logiciel précis (Photoshop, appareil photo…)."""
    q = getattr(img, "quantization", None)
    if img.format != "JPEG" or not q:
        return None
    tables = {k: list(v) for k, v in sorted(q.items())}
    out: dict = {"tables": len(tables), "values": {str(k): v for k, v in tables.items()}}
    luma = tables.get(0)
    if luma and len(luma) == 64:
        quality, gap = _estimate(luma, STD_LUMA)
        out["estimated_quality"] = quality
        out["standard"] = gap == 0
        chroma = tables.get(1)
        if chroma and len(chroma) == 64:
            out["standard"] = out["standard"] and _ijg_table(STD_CHROMA, quality) == chroma
        out["note"] = ((f"Tables standard libjpeg, qualité ≈ {quality} : export logiciel courant ou recompression "
                        "(réseau social, messagerie).") if out["standard"] else
                       (f"Tables non standard (qualité équivalente ≈ {quality}) : propres à un appareil ou à un "
                        "logiciel. À comparer avec des photos du même modèle d'appareil.")) + " " + NOTE
    return out


def _dhash(img: Image.Image, size: int = 8) -> int:
    g = img.convert("L").resize((size + 1, size), Image.Resampling.LANCZOS)
    px = g.tobytes()
    bits = 0
    for r in range(size):
        for c in range(size):
            bits = (bits << 1) | (px[r * (size + 1) + c] > px[r * (size + 1) + c + 1])
    return bits


def exif_thumbnail(img: Image.Image) -> dict | None:
    """Vignette JPEG incorporée à l'EXIF (IFD1) comparée à l'image : si elles diffèrent nettement, l'image a pu être
    recadrée ou modifiée après la prise de vue sans que le logiciel ne régénère la vignette."""
    raw = img.info.get("exif")
    if not raw:
        return None
    try:
        ifd1 = img.getexif().get_ifd(ExifTags.IFD.IFD1)
    except Exception:  # EXIF mal formé : pas de vignette exploitable
        return None
    offset, length = ifd1.get(0x0201), ifd1.get(0x0202)
    if not offset or not length:
        return None
    tiff = raw[6:] if raw.startswith(b"Exif\x00\x00") else raw
    blob = tiff[offset:offset + length]
    if not blob.startswith(b"\xff\xd8"):
        return {"present": True, "readable": False}
    try:
        thumb = Image.open(io.BytesIO(blob))
        thumb.load()
    except Exception:
        return {"present": True, "readable": False}
    main = img.convert("RGB")
    distance = bin(_dhash(main) ^ _dhash(thumb)).count("1")
    ratio_main = img.width / img.height
    ratio_thumb = thumb.width / thumb.height
    out = {"present": True, "readable": True, "width": thumb.width, "height": thumb.height,
           "distance": distance, "ratio_differs": abs(ratio_main - ratio_thumb) > 0.03 * ratio_main,
           "image": _png_data_url(thumb.convert("RGB"))}
    out["differs"] = distance > 12 or out["ratio_differs"]
    out["note"] = (("La vignette EXIF ne correspond pas à l'image (contenu ou cadrage différent) : l'image a pu être "
                    "recadrée ou retouchée après la prise de vue. ") if out["differs"] else
                   "La vignette EXIF correspond à l'image. ") + NOTE
    return out


def analyze(img: Image.Image) -> dict:
    out: dict = {"note": NOTE}
    for key, fn in (("ela", ela), ("quantization", quantization), ("thumbnail", exif_thumbnail)):
        try:
            out[key] = fn(img)
        except Exception:  # fichier atypique : cet indice manque, les autres restent
            out[key] = None
    return out

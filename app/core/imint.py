"""IMINT / GEOINT : analyse d'une image envoyée ou d'une image en ligne. Rien n'est enregistré sur le disque.

- métadonnées EXIF : appareil, objectif, date de prise de vue, logiciel, auteur/copyright, GPS ;
- GPS -> adresse approximative (Nominatim / OpenStreetMap, 1 requête/s, cache) et liens de carte ;
- empreinte perceptuelle (dHash 64 bits) pour comparer avec des avatars ;
- liens de recherche d'image inversée (Google Lens, Yandex, Bing, TinEye) quand l'image a une URL publique ;
- métadonnées étendues lues localement (imint_meta) : XMP, IPTC, manifeste C2PA, marqueurs d'IA générative ;
- indices de retouche (imint_forensics) : ELA, tables de quantification JPEG, vignette EXIF (indices, pas verdict) ;
- position du soleil au lieu et à l'heure de la prise de vue (imint_sun, calcul local) si l'heure UTC est établie.
Une image republiée par un réseau social a presque toujours perdu son EXIF : c'est signalé, pas une erreur.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import warnings
from datetime import datetime, timedelta, timezone
from urllib.parse import quote, urljoin

import httpx
from PIL import ExifTags, Image, ImageOps

from app.core import imint_forensics, imint_meta, imint_sun, store
from app.core.http import PANDITE_UA
from app.core.imint_similarity import image_history
from app.core.public_http import public_stream

MAX_BYTES = 15 * 1024 * 1024
Image.MAX_IMAGE_PIXELS = 50_000_000  # au-delà : erreur (bombe de décompression)
# composants affichés dans la liste des modules de l'interface (type d'entrée « image »)
COMPONENTS = [
    ("image_exif", "Métadonnées EXIF : appareil, objectif, date de prise de vue, logiciel, auteur, n° de série"),
    ("image_geoloc", "Position GPS de la photo -> adresse (OpenStreetMap / Nominatim) et liens de cartes, Street View, Esri Wayback"),
    ("image_hash", "Empreintes SHA-256 et dHash (comparaison avec d'autres images ou avatars)"),
    ("image_similarity", "Indices de recadrage ou d'annotation par comparaison locale des blocs en session"),
    ("image_reverse", "Recherche d'image inversée : Google Lens, Yandex, Bing, TinEye"),
    ("image_sun", "Position du soleil (azimut, élévation, ombres) au lieu et à l'heure de la photo : calcul local"),
    ("image_weather", "Météo historique (Open-Meteo) au lieu et à l'heure de la photo : sur demande, coordonnées seules"),
    ("image_nearby", "Articles Wikipedia et photos Wikimedia Commons autour du point GPS : sur demande"),
    ("image_forensics", "Indices de retouche : ELA, tables de quantification JPEG, vignette EXIF (jamais un verdict)"),
    ("image_meta", "XMP, IPTC, manifeste C2PA (lu, non vérifié) et marqueurs d'IA générative : indices, jamais preuve"),
]
NOMINATIM = "https://nominatim.openstreetmap.org/reverse"
UA = {"User-Agent": PANDITE_UA}
KEEP_TAGS = {"Make", "Model", "LensModel", "Software", "DateTimeOriginal", "DateTime", "Artist", "Copyright",
             "ImageDescription", "XPAuthor", "XPComment", "BodySerialNumber", "OffsetTimeOriginal", "UserComment"}
# en-tête de 8 octets de UserComment (jeu de caractères)
USER_COMMENT_CODES = {b"ASCII\x00\x00\x00": "ascii", b"UNICODE\x00": "utf-16", b"JIS\x00\x00\x00\x00\x00": "shift_jis"}


def dhash(img: Image.Image, size: int = 8) -> str:
    """Empreinte perceptuelle : deux images proches (recadrage léger, compression) ont peu de bits différents."""
    g = img.convert("L").resize((size + 1, size), Image.Resampling.LANCZOS)
    px = list(g.tobytes())  # mode « L » : un octet par pixel (getdata est déprécié dans Pillow 13)
    bits = "".join("1" if px[r * (size + 1) + c] > px[r * (size + 1) + c + 1] else "0"
                   for r in range(size) for c in range(size))
    return f"{int(bits, 2):0{size * size // 4}x}"


def _ratio(v) -> float:
    return float(v[0]) / float(v[1]) if isinstance(v, tuple) else float(v)


def _dms(values, ref) -> float | None:
    try:
        d, m, s = (_ratio(x) for x in values)
    except (TypeError, ValueError, ZeroDivisionError):
        return None
    deg = d + m / 60 + s / 3600
    return -deg if ref in ("S", "W") else deg


def read_exif(img: Image.Image) -> tuple[dict, dict | None]:
    exif = img.getexif()
    tags: dict = {}
    for ifd in (exif, exif.get_ifd(ExifTags.IFD.Exif)):
        for k, v in ifd.items():
            name = ExifTags.TAGS.get(k, str(k))
            if name in KEEP_TAGS and v not in (None, b"", ""):
                if name == "UserComment" and isinstance(v, bytes):
                    head = v[:8]
                    v = v[8:] if head in USER_COMMENT_CODES or head == b"\x00" * 8 else v
                    v = v.decode(USER_COMMENT_CODES.get(head, "utf-8"), errors="ignore").strip("\x00 ")
                    if not v:
                        continue
                elif isinstance(v, bytes):
                    v = v.decode("utf-16-le" if name.startswith("XP") else "utf-8", errors="ignore").strip("\x00 ")
                tags[name] = str(v).strip()
    gps = None
    g = exif.get_ifd(ExifTags.IFD.GPSInfo)
    if g:
        lat, lon = _dms(g.get(2), g.get(1)), _dms(g.get(4), g.get(3))
        if lat is not None and lon is not None and (lat, lon) != (0.0, 0.0):
            gps = {"lat": round(lat, 6), "lon": round(lon, 6)}
            if g.get(6) is not None:
                gps["altitude_m"] = round(_ratio(g.get(6)), 1)
            utc = _gps_utc(g.get(29), g.get(7))
            if utc:
                gps["utc"] = utc
    return tags, gps


def _gps_utc(date, hms) -> str | None:
    """GPSDateStamp (« AAAA:MM:JJ ») + GPSTimeStamp (3 rationnels) : heure UTC donnée par le récepteur GPS."""
    if not isinstance(date, str) or not isinstance(hms, tuple) or len(hms) != 3:
        return None
    try:
        h, m, sec = (_ratio(x) for x in hms)
        t = datetime.strptime(date.strip(), "%Y:%m:%d").replace(tzinfo=timezone.utc)
        t += timedelta(hours=h, minutes=m, seconds=sec)
    except (TypeError, ValueError, ZeroDivisionError, OverflowError):
        return None
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def capture_time(tags: dict, gps: dict | None) -> dict | None:
    """Heure de prise de vue : locale EXIF (+ fuseau OffsetTimeOriginal) et, si possible, heure UTC.
    Sans fuseau ni heure GPS, l'heure UTC reste inconnue : on ne devine pas le fuseau."""
    out: dict = {}
    local = tags.get("DateTimeOriginal")
    if local:
        out["local"] = local
        offset = tags.get("OffsetTimeOriginal")
        if offset:
            out["offset"] = offset
            try:
                t = imint_sun.parse_when(local, offset)
                if t.tzinfo:
                    out["utc"] = t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
                    out["source"] = "heure EXIF + fuseau EXIF"
            except ValueError:
                pass
    if "utc" not in out and gps and gps.get("utc"):
        out["utc"], out["source"] = gps["utc"], "heure GPS (UTC)"
    return out or None


def sun_at(lat: float, lon: float, when: datetime) -> dict:
    """Position du soleil à l'instant donné + course de la journée (heure locale de `when`)."""
    return {**imint_sun.sun_position(lat, lon, when), "course": imint_sun.day_course(lat, lon, when),
            "note": imint_sun.NOTE}


def map_links(lat: float, lon: float) -> dict:
    return {
        "openstreetmap": f"https://www.openstreetmap.org/?mlat={lat}&mlon={lon}#map=17/{lat}/{lon}",
        "google_maps": f"https://www.google.com/maps/search/?api=1&query={lat},{lon}",
        "google_street_view": f"https://www.google.com/maps/@?api=1&map_action=pano&viewpoint={lat},{lon}",
        "mapillary": f"https://www.mapillary.com/app/?lat={lat}&lng={lon}&z=17",
        # imagerie satellite historique Esri : paramètre « mapCenter=lon,lat,zoom » (lu dans le code de l'appli
        # livingatlas.arcgis.com/wayback le 2026-12-09) ; simple lien, rien n'est envoyé par le serveur
        "esri_wayback": f"https://livingatlas.arcgis.com/wayback/#mapCenter={lon}%2C{lat}%2C17&mode=explore",
    }


def reverse_search_links(url: str) -> dict:
    u = quote(url, safe="")
    return {
        "google_lens": f"https://lens.google.com/uploadbyurl?url={u}",
        "yandex": f"https://yandex.com/images/search?rpt=imageview&url={u}",
        "bing": f"https://www.bing.com/images/search?view=detailv2&iss=sbi&q=imgurl:{u}",
        "tineye": f"https://tineye.com/search?url={u}",
    }


async def reverse_geocode(lat: float, lon: float, client: httpx.AsyncClient) -> str | None:
    key = f"{lat:.5f},{lon:.5f}"
    cached = await store.cache_get("nominatim", key)
    if cached is not None:
        return cached or None
    if not await store.take_quota("nominatim", 1, 1.1):  # politique d'usage : 1 requête par seconde
        return None
    try:
        r = await client.get(NOMINATIM, params={"lat": lat, "lon": lon, "format": "jsonv2", "accept-language": "fr"},
                             headers=UA, timeout=10)
        address = r.json().get("display_name") if r.status_code == 200 else None
    except (httpx.HTTPError, ValueError):
        return None
    await store.cache_set("nominatim", key, address or "", 30 * 24 * 3600)
    return address


async def fetch_image(url: str, *, max_bytes: int = MAX_BYTES) -> bytes:
    """Téléchargement borné : chaque saut de redirection doit viser une adresse publique (pas 127.0.0.1,
    192.168.x, métadonnées cloud…), et le flux est coupé à la taille demandée (15 Mio par défaut)."""
    for _ in range(5):
        async with public_stream(url, headers=UA, timeout=20) as r:
            if r.is_redirect and "location" in r.headers:
                url = urljoin(url, r.headers["location"])
                continue
            r.raise_for_status()
            if not r.headers.get("content-type", "").startswith("image/"):
                raise ValueError("l'adresse ne renvoie pas une image")
            buf = bytearray()
            async for chunk in r.aiter_bytes():
                if len(buf) + len(chunk) > max_bytes:
                    raise ValueError(f"image trop lourde ({max_bytes // (1024 * 1024)} Mo max)")
                buf += chunk
            return bytes(buf)
    raise ValueError("trop de redirections")


def read_meta(img: Image.Image, data: bytes, exif: dict) -> dict:
    """XMP, IPTC, C2PA et marqueurs IA : lus dans les octets, aucune requête. Une erreur de lecture d'un bloc
    n'empêche pas les autres."""
    def safe(fn, *args, default):
        try:
            return fn(*args)
        except Exception:  # fichier mal formé : ce bloc est ignoré, ce n'est qu'un indice
            return default
    xmp = safe(imint_meta.read_xmp, img, default={})
    iptc = safe(imint_meta.read_iptc, img, default={})
    c2pa = safe(imint_meta.read_c2pa, img, data, default={"present": False})
    markers = safe(imint_meta.ai_markers, img, exif, xmp, iptc, c2pa, default=[])
    return _jsonable({"xmp": xmp, "iptc": iptc, "c2pa": c2pa, "ai_markers": markers, "note": imint_meta.NOTE})


def _jsonable(v, depth: int = 0):
    """Valeurs lues dans un fichier arbitraire (CBOR, XMP) -> JSON sûr : octets abrégés, profondeur bornée."""
    if depth > 8:
        return None
    if isinstance(v, dict):
        return {str(k): _jsonable(x, depth + 1) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_jsonable(x, depth + 1) for x in v]
    if isinstance(v, bytes):
        return f"<{len(v)} octets>"
    if v is None or isinstance(v, (str, int, bool)):
        return v
    if isinstance(v, float):
        return v if v == v and abs(v) != float("inf") else None
    return str(v)


async def analyze(data: bytes, client: httpx.AsyncClient, source_url: str | None = None, *, sid: str | None = None) -> dict:
    if len(data) > MAX_BYTES:
        raise ValueError("image trop lourde (15 Mo max)")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            img = Image.open(io.BytesIO(data))
            img.load()
    except (Image.DecompressionBombError, Image.DecompressionBombWarning) as e:
        raise ValueError("L’image contient trop de pixels pour être analysée.") from e
    except Exception as e:  # les décodeurs Pillow signalent les fichiers tronqués de plusieurs façons
        raise ValueError("Impossible de lire l’image. Le fichier est endommagé ou son format est incompatible.") from e
    tags, gps = read_exif(img)
    out = {
        "format": img.format, "width": img.width, "height": img.height, "bytes": len(data),
        "sha256": hashlib.sha256(data).hexdigest(), "dhash": dhash(img),
        "exif": tags, "gps": gps,
        "notes": [],
    }
    out["meta"] = read_meta(img, data, tags)
    out["forensics"] = imint_forensics.analyze(img)
    if not tags and not gps:
        out["notes"].append("Aucune métadonnée EXIF : image probablement republiée par un réseau social "
                            "(ils les suppriment) ou nettoyée.")
    if gps:
        gps["address"] = await reverse_geocode(gps["lat"], gps["lon"], client)
        gps["maps"] = map_links(gps["lat"], gps["lon"])
    out["capture"] = capture_time(tags, gps)
    cap = out["capture"]
    if gps and cap and cap.get("utc"):
        # heure locale avec fuseau si connue (course du soleil affichée en heure locale), sinon UTC
        when = imint_sun.parse_when(cap["local"], cap["offset"]) if cap.get("offset") and cap.get("source", "").startswith(
            "heure EXIF") else imint_sun.parse_when(cap["utc"])
        try:
            out["sun"] = sun_at(gps["lat"], gps["lon"], when)
        except ValueError:
            pass
    if sid:
        out["similarity"] = await asyncio.to_thread(image_history.analyze, sid, img, out["sha256"])
    if source_url:
        out["reverse_search"] = reverse_search_links(source_url)
        # L'aperçu utilise les octets déjà validés et téléchargés par le serveur.
        img.thumbnail((480, 480))
        preview = io.BytesIO()
        thumbnail = ImageOps.exif_transpose(img).convert("RGBA")
        thumbnail.info.clear()
        thumbnail.save(preview, format="PNG")
        out["preview"] = "data:image/png;base64," + base64.b64encode(preview.getvalue()).decode("ascii")
    else:
        out["notes"].append("Recherche inversée : déposez l'image vous-même sur Google Lens, Yandex, Bing ou "
                            "TinEye (liens ci-dessous), ou donnez une adresse d'image publique.")
        out["reverse_search_upload"] = {"google_lens": "https://lens.google.com/", "yandex": "https://yandex.com/images/",
                                        "bing": "https://www.bing.com/visualsearch", "tineye": "https://tineye.com/"}
    return out

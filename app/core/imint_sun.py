"""Position du soleil calculée localement (aucune requête) pour la chronolocalisation d'une photo.

Algorithme de la NOAA (feuille « Solar Calculations », d'après Meeus) : précision de l'ordre de la minute d'arc
entre 1800 et 2100, largement suffisante pour comparer avec la direction et la longueur des ombres d'une photo.
Le calcul n'a de sens que si l'heure UTC de la prise de vue est établie (fuseau EXIF, heure GPS ou hypothèse
saisie par l'utilisateur) : sans fuseau, une heure EXIF « locale » peut être décalée de plusieurs heures.
"""
from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone

NOTE = ("Calcul astronomique local, fiable seulement si l'heure UTC et la position sont justes : comparez la "
        "direction et la longueur des ombres de la photo (indice, pas une preuve de l'heure).")
POINTS = ("N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE", "S", "SSO", "SO", "OSO", "O", "ONO", "NO", "NNO")


def _julian_day(t: datetime) -> float:
    return t.timestamp() / 86400.0 + 2440587.5


def _refraction(elevation: float) -> float:
    """Correction de réfraction atmosphérique de la NOAA (en degrés)."""
    if elevation > 85:
        return 0.0
    te = math.tan(math.radians(elevation))
    if elevation > 5:
        arcsec = 58.1 / te - 0.07 / te ** 3 + 0.000086 / te ** 5
    elif elevation > -0.575:
        arcsec = 1735 + elevation * (-518.2 + elevation * (103.4 + elevation * (-12.79 + elevation * 0.711)))
    else:
        arcsec = -20.774 / te
    return arcsec / 3600.0


def compass(azimuth: float) -> str:
    return POINTS[int((azimuth % 360) / 22.5 + 0.5) % 16]


def sun_position(lat: float, lon: float, when: datetime) -> dict:
    """Azimut (degrés depuis le nord, sens horaire) et élévation (degrés, réfraction comprise) du soleil."""
    if when.tzinfo is None:
        raise ValueError("heure sans fuseau : impossible de situer le soleil")
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise ValueError("coordonnées hors limites")
    t = when.astimezone(timezone.utc)
    jc = (_julian_day(t) - 2451545.0) / 36525.0
    l0 = (280.46646 + jc * (36000.76983 + jc * 0.0003032)) % 360
    m = 357.52911 + jc * (35999.05029 - 0.0001537 * jc)
    e = 0.016708634 - jc * (0.000042037 + 0.0000001267 * jc)
    mr = math.radians(m)
    center = (math.sin(mr) * (1.914602 - jc * (0.004817 + 0.000014 * jc))
              + math.sin(2 * mr) * (0.019993 - 0.000101 * jc) + math.sin(3 * mr) * 0.000289)
    omega = math.radians(125.04 - 1934.136 * jc)
    app_long = l0 + center - 0.00569 - 0.00478 * math.sin(omega)
    obliq = 23 + (26 + (21.448 - jc * (46.815 + jc * (0.00059 - jc * 0.001813))) / 60) / 60
    obliq_corr = math.radians(obliq + 0.00256 * math.cos(omega))
    decl = math.asin(math.sin(obliq_corr) * math.sin(math.radians(app_long)))
    y = math.tan(obliq_corr / 2) ** 2
    l0r = math.radians(l0)
    eq_time = 4 * math.degrees(y * math.sin(2 * l0r) - 2 * e * math.sin(mr) + 4 * e * y * math.sin(mr) * math.cos(2 * l0r)
                               - 0.5 * y * y * math.sin(4 * l0r) - 1.25 * e * e * math.sin(2 * mr))
    minutes = t.hour * 60 + t.minute + t.second / 60 + t.microsecond / 6e7
    true_solar = (minutes + eq_time + 4 * lon) % 1440
    hour_angle = true_solar / 4 - 180 if true_solar >= 0 else true_solar / 4 + 180
    latr, har = math.radians(lat), math.radians(hour_angle)
    cos_zen = math.sin(latr) * math.sin(decl) + math.cos(latr) * math.cos(decl) * math.cos(har)
    zen = math.acos(max(-1.0, min(1.0, cos_zen)))
    denom = math.cos(latr) * math.sin(zen)
    if abs(denom) < 1e-9:  # soleil au zénith ou observateur au pôle : azimut indéfini
        azimuth = 180.0
    else:
        a = math.degrees(math.acos(max(-1.0, min(1.0, (math.sin(latr) * math.cos(zen) - math.sin(decl)) / denom))))
        azimuth = (a + 180) % 360 if hour_angle > 0 else (540 - a) % 360
    elevation = 90 - math.degrees(zen)
    elevation += _refraction(elevation)
    out = {"azimuth": round(azimuth, 1), "elevation": round(elevation, 1), "compass": compass(azimuth),
           "utc": t.strftime("%Y-%m-%dT%H:%M:%SZ"), "daylight": elevation > -0.833}
    if elevation > 0.5:
        out["shadow_azimuth"] = round((azimuth + 180) % 360, 1)
        out["shadow_compass"] = compass(azimuth + 180)
        out["shadow_ratio"] = round(1 / math.tan(math.radians(elevation)), 2)  # longueur d'ombre pour 1 m de hauteur
    return out


def day_course(lat: float, lon: float, when: datetime, step_min: int = 30) -> list[dict]:
    """Course du soleil sur la journée (heure locale de `when`), pour comparer une ombre avec plusieurs heures."""
    local = when.replace(hour=0, minute=0, second=0, microsecond=0)
    rows = []
    for k in range(0, 24 * 60, step_min):
        t = local + timedelta(minutes=k)
        p = sun_position(lat, lon, t)
        if p["elevation"] > -1:
            rows.append({"local": t.strftime("%H:%M"), "azimuth": p["azimuth"], "elevation": p["elevation"],
                         "shadow_azimuth": p.get("shadow_azimuth"), "shadow_ratio": p.get("shadow_ratio")})
    return rows


def parse_when(value: str, offset: str | None = None) -> datetime:
    """« 2024-06-21T13:51 », « 2024:06:21 13:51:00 » (+ décalage « +02:00 ») ou ISO avec fuseau/Z."""
    v = value.strip().replace("Z", "+00:00")
    if len(v) >= 10 and v[4] == ":" and v[7] == ":":  # format EXIF
        v = v[:4] + "-" + v[5:7] + "-" + v[8:10] + v[10:]
    v = v.replace(" ", "T", 1)
    try:
        t = datetime.fromisoformat(v)
    except ValueError as e:
        raise ValueError("date illisible (attendu AAAA-MM-JJTHH:MM)") from e
    if t.tzinfo is None and offset:
        try:
            t = datetime.fromisoformat(t.strftime("%Y-%m-%dT%H:%M:%S") + offset.strip())
        except ValueError as e:
            raise ValueError("décalage horaire illisible (attendu +HH:MM)") from e
    return t

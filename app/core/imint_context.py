"""Contexte d'une photo à partir de son lieu / heure : appels externes, SEULEMENT sur clic de l'utilisateur
(route POST /api/image/weather, après acceptation des conditions). Rien n'est envoyé
de l'image elle-même : seulement des coordonnées et une date.

- Open-Meteo, API d'archive (réanalyses ERA5 / ERA5-Land, sans clé, CC BY 4.0) : météo heure par heure depuis 1940.
  Testé le 2026-12-09 : `archive-api.open-meteo.com/v1/archive?latitude=…&longitude=…&start_date=…&end_date=…
  &hourly=…&timezone=GMT` -> {"latitude", "longitude", "elevation", "hourly": {"time": [...], <variable>: [...]}} ;
  erreur -> HTTP 400 {"error": true, "reason": "..."} (latitude hors limites, date après aujourd'hui…).
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import httpx

from app.core import store
from app.core.http import PANDITE_UA

OPEN_METEO = "https://archive-api.open-meteo.com/v1/archive"
HOURLY = ("temperature_2m", "relative_humidity_2m", "precipitation", "snowfall", "weather_code", "cloud_cover",
          "wind_speed_10m", "wind_direction_10m")
# codes météo WMO utilisés par Open-Meteo (documentation de l'API, « WMO Weather interpretation codes »)
WMO = {0: "ciel dégagé", 1: "plutôt dégagé", 2: "partiellement nuageux", 3: "couvert", 45: "brouillard",
       48: "brouillard givrant", 51: "bruine légère", 53: "bruine modérée", 55: "bruine dense",
       56: "bruine verglaçante légère", 57: "bruine verglaçante dense", 61: "pluie faible", 63: "pluie modérée",
       65: "pluie forte", 66: "pluie verglaçante faible", 67: "pluie verglaçante forte", 71: "neige faible",
       73: "neige modérée", 75: "neige forte", 77: "grains de neige", 80: "averses faibles", 81: "averses modérées",
       82: "averses violentes", 85: "averses de neige faibles", 86: "averses de neige fortes", 95: "orage",
       96: "orage avec grêle faible", 99: "orage avec grêle forte"}
WEATHER_NOTE = ("Réanalyse météo (maille d'environ 10 à 25 km, pas une observation sur place) : à comparer avec le ciel, "
                "le sol et les vêtements visibles sur la photo. Indice, pas une preuve. Données : Open-Meteo.com (CC BY 4.0).")
UA = {"User-Agent": PANDITE_UA}


async def weather(lat: float, lon: float, when: datetime, client: httpx.AsyncClient) -> dict:
    """Météo de l'heure la plus proche de `when` (doit porter un fuseau) au point donné."""
    if when.tzinfo is None:
        raise ValueError("heure sans fuseau : impossible de choisir l'heure météo")
    t = (when.astimezone(timezone.utc) + timedelta(minutes=30)).replace(minute=0, second=0, microsecond=0)
    if t.date() > datetime.now(timezone.utc).date():
        raise ValueError("date dans le futur : pas d'archive météo")
    day = t.date().isoformat()
    key = f"{lat:.3f},{lon:.3f},{day}"
    data = await store.cache_get("open_meteo", key)
    if data is None:
        try:
            r = await client.get(OPEN_METEO, params={
                "latitude": lat, "longitude": lon, "start_date": day, "end_date": day,
                "hourly": ",".join(HOURLY), "timezone": "GMT"}, headers=UA, timeout=15)
            data = r.json()
        except (httpx.HTTPError, ValueError) as e:
            return {"error": f"Open-Meteo injoignable ({type(e).__name__})"}
        if r.status_code != 200 or data.get("error"):
            return {"error": f"Open-Meteo : {data.get('reason') or r.status_code}"}
    hourly = data.get("hourly") or {}
    times = hourly.get("time") or []
    target = t.strftime("%Y-%m-%dT%H:00")
    if target not in times:
        return {"error": "heure absente de la réponse Open-Meteo"}
    i = times.index(target)

    def at(name):
        values = hourly.get(name) or []
        return values[i] if i < len(values) else None
    if at("temperature_2m") is None:
        return {"error": "données pas encore disponibles pour cette date (l'archive a quelques jours de retard)"}
    await store.cache_set("open_meteo", key, data, 30 * 24 * 3600)
    temps = [v for v in hourly.get("temperature_2m", []) if v is not None]
    rain = [v for v in hourly.get("precipitation", []) if v is not None]
    code = at("weather_code")
    return {
        "hour_utc": target + "Z", "grid": {"lat": data.get("latitude"), "lon": data.get("longitude"),
                                           "elevation_m": data.get("elevation")},
        "weather": WMO.get(code, f"code {code}") if code is not None else None, "weather_code": code,
        "temperature_c": at("temperature_2m"), "humidity_pct": at("relative_humidity_2m"),
        "precipitation_mm": at("precipitation"), "snowfall_cm": at("snowfall"), "cloud_cover_pct": at("cloud_cover"),
        "wind_kmh": at("wind_speed_10m"), "wind_direction_deg": at("wind_direction_10m"),
        "day_utc": {"date": day, "tmin_c": min(temps) if temps else None, "tmax_c": max(temps) if temps else None,
                    "precipitation_mm": round(sum(rain), 1) if rain else None},
        "note": WEATHER_NOTE,
    }

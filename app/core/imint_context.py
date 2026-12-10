"""Contexte d'une photo à partir de son lieu / heure : appels externes, SEULEMENT sur clic de l'utilisateur
(routes POST /api/image/weather et /api/image/nearby, après acceptation des conditions). Rien n'est envoyé
de l'image elle-même : seulement des coordonnées et une date.

- Open-Meteo, API d'archive (réanalyses ERA5 / ERA5-Land, sans clé, CC BY 4.0) : météo heure par heure depuis 1940.
  Testé le 2026-12-09 : `archive-api.open-meteo.com/v1/archive?latitude=…&longitude=…&start_date=…&end_date=…
  &hourly=…&timezone=GMT` -> {"latitude", "longitude", "elevation", "hourly": {"time": [...], <variable>: [...]}} ;
  erreur -> HTTP 400 {"error": true, "reason": "..."} (latitude hors limites, date après aujourd'hui…).
- Wikipedia (list=geosearch, rayon 10 à 10 000 m) et Wikimedia Commons (generator=geosearch, espace de noms 6 =
  fichiers, prop=imageinfo pour les vignettes) : articles et photos géolocalisés autour du point, pour comparer.
  Commons répond parfois {"error": {"code": "cirrussearch-too-busy-error"}} : signalé, l'utilisateur réessaie.
  Wikimedia renvoie 403 (« Please respect our robot policy ») aux requêtes HTTP/1.1 de httpx quel que soit le
  User-Agent, alors que curl, urllib et httpx en HTTP/2 passent (testé le 2026-12-09) : client HTTP/2 dédié (h2).
"""
from __future__ import annotations

from contextlib import nullcontext
from datetime import datetime, timedelta, timezone

import httpx

from app.core import store, wikimedia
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
WIKI = "https://{lang}.wikipedia.org/w/api.php"
COMMONS = "https://commons.wikimedia.org/w/api.php"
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


async def _mediawiki(client: httpx.AsyncClient, url: str, params: dict,
                     headers: dict[str, str]) -> tuple[dict | None, str | None]:
    try:
        r = await client.get(url, params={**params, "format": "json", "formatversion": 2},
                             headers=headers, timeout=15, follow_redirects=False)
        data = r.json()
    except (httpx.HTTPError, ValueError) as e:
        return None, f"injoignable ({type(e).__name__})"
    if r.status_code != 200:
        return None, f"HTTP {r.status_code}"
    if "error" in data:
        code = data["error"].get("code", "erreur")
        return None, "service surchargé, réessayez dans un instant" if "too-busy" in code else code
    return data, None


def wikimedia_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(http2=True, timeout=15)


async def nearby(lat: float, lon: float, client: httpx.AsyncClient | None = None, radius: int = 1000,
                 lang: str = "fr") -> dict:
    """Articles Wikipedia et photos Commons géolocalisés autour du point (photos de référence à comparer).
    Sans client fourni, un client HTTP/2 est ouvert pour l'occasion (voir l'en-tête du module)."""
    headers = wikimedia.headers()
    if headers is None:
        return {"action": "login_required", "url": wikimedia.ACCOUNTS_URL, "error": wikimedia.CONTACT_REQUIRED}
    async with nullcontext(client) if client is not None else wikimedia_client() as c:
        return await _nearby(lat, lon, c, radius, lang, headers)


async def _nearby(lat: float, lon: float, client: httpx.AsyncClient, radius: int, lang: str,
                  headers: dict[str, str]) -> dict:
    radius = max(10, min(int(radius), 10_000))
    lang = lang if lang in ("fr", "en") else "fr"
    coord = f"{lat}|{lon}"
    out: dict = {"radius_m": radius, "lang": lang, "articles": [], "photos": []}
    wiki, err = await _mediawiki(client, WIKI.format(lang=lang), {
        "action": "query", "list": "geosearch", "gscoord": coord, "gsradius": radius, "gslimit": 15}, headers)
    if err:
        out["articles_error"] = f"Wikipedia : {err}"
    else:
        for a in (wiki.get("query") or {}).get("geosearch", []):
            out["articles"].append({"title": a.get("title"), "distance_m": round(a.get("dist", 0)),
                                    "lat": a.get("lat"), "lon": a.get("lon"),
                                    "url": f"https://{lang}.wikipedia.org/?curid={a.get('pageid')}"})
    commons, err = await _mediawiki(client, COMMONS, {
        "action": "query", "generator": "geosearch", "ggscoord": coord, "ggsradius": radius, "ggslimit": 16,
        "ggsnamespace": 6, "prop": "imageinfo|coordinates", "iiprop": "url", "iiurlwidth": 240}, headers)
    if err:
        out["photos_error"] = f"Commons : {err}"
    else:
        pages = (commons.get("query") or {}).get("pages", [])
        for p in sorted(pages, key=lambda p: p.get("index", 0)):
            info = (p.get("imageinfo") or [{}])[0]
            c = (p.get("coordinates") or [{}])[0]
            if not info.get("descriptionurl", "").startswith("https://commons.wikimedia.org/"):
                continue
            thumb = info.get("thumburl", "")
            out["photos"].append({"title": p.get("title", "").removeprefix("File:"), "page": info["descriptionurl"],
                                  "thumb": thumb if thumb.startswith("https://") else None,
                                  "lat": c.get("lat"), "lon": c.get("lon")})
    out["note"] = ("Photos et articles géolocalisés par leurs auteurs : à comparer avec la photo (bâtiments, relief, "
                   "mobilier urbain). Les vignettes sont chargées depuis Wikimedia par votre navigateur.")
    return out

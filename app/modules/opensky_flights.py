"""Vols OpenSky calculés pour les deux derniers jours complets en UTC."""
from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone

import httpx

from app.core.company import info
from app.core.inputs import ICAO24_RE
from app.core.models import InputType, Query, Result
from app.core.registry import module
from app.modules import opensky_metadata
from app.modules._personal_sources import access_token, consult, key_required, personal_key

# vérifié sur la documentation du 2026-12-11 et par curl anonyme (vols 403, OAuth 401)
# https://openskynetwork.github.io/opensky-api/rest.html#flights-by-aircraft
# https://opensky-network.org/about/terms-of-use
MODULE = "opensky_flights"
API = "https://opensky-network.org/api/flights/aircraft"
TOKEN = "https://auth.opensky-network.org/auth/realms/opensky-network/protocol/openid-connect/token"


def _date(timestamp: int) -> str:
    return datetime.fromtimestamp(timestamp, timezone.utc).isoformat()


@module(name=MODULE, inputs={InputType.AIRCRAFT}, timeout=60, account=MODULE,
        description="OpenSky : vols des deux derniers jours UTC, sur un serveur autorisé par OpenSky")
async def run(query: Query, client: httpx.AsyncClient) -> list[Result]:
    result = info(MODULE, "OpenSky · Vols", None, "https://opensky-network.org/data/api", "opensky-network.org")
    key = personal_key(MODULE)
    if not key:
        return [key_required(result, MODULE)]
    if os.environ.get("PANDITE_OPENSKY_LICENSED") != "1":
        result.url = "https://opensky-network.org/about/terms-of-use"
        result.status_detail = "action_required"
        result.error = "Activation par l’exploitant après accord écrit d’OpenSky"
        result.data = {"_action_label": "Conditions OpenSky"}
        return [result]

    icao = query.value
    if not ICAO24_RE.fullmatch(icao):
        try:
            addresses = {a.icao24 for a in await opensky_metadata.find_aircraft(client, icao)}
        except (httpx.HTTPError, ValueError, opensky_metadata.zipfile.BadZipFile, opensky_metadata.csv.Error):
            addresses = set()
        if len(addresses) != 1:
            result.error = "adresse ICAO 24 bits requise : immatriculation absente ou non résolue de façon unique"
            result.status_detail = "action_required"
            return [result]
        icao = addresses.pop()

    midnight = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    begin, end = int((midnight - timedelta(days=2)).timestamp()), int(midnight.timestamp()) - 1
    url = str(httpx.URL(API, params={"icao24": icao, "begin": begin, "end": end}))
    result.evidence_url = url

    async def fetch() -> dict:
        token = await access_token(client, TOKEN, key, basic=False)
        response = await client.get(url, headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
                                    follow_redirects=False, timeout=10)
        if response.status_code == 404:
            flights = []
        else:
            response.raise_for_status()
            flights = [{
                "première observation UTC": _date(row["firstSeen"]),
                "dernière observation UTC": _date(row["lastSeen"]),
                "départ estimé": row.get("estDepartureAirport"),
                "arrivée estimée": row.get("estArrivalAirport"),
                "indicatif": (row.get("callsign") or "").strip() or None,
            } for row in response.json() if row["icao24"] == icao]
            flights.sort(key=lambda flight: flight["dernière observation UTC"], reverse=True)
        return {"icao24": icao, "début UTC": _date(begin), "fin UTC": _date(end),
                "vols": flights[:20], "total OpenSky": len(flights)}

    # Deux partitions UTC, 30 crédits par appel sur le quota journalier de 4 000.
    return [await consult(result, MODULE, key, url, 60, 86400, fetch, per_key=True)]

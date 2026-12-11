"""Recherche locale dans le dernier instantané ZIP stable de la base OpenSky."""
from __future__ import annotations

import asyncio
import csv
import io
import time
import zipfile
from collections import defaultdict
from dataclasses import dataclass

import httpx

from app.core.company import info
from app.core.inputs import ICAO24_RE
from app.core.keyed_report import CACHE_TTL
from app.core.models import InputType, Query, Result
from app.core.registry import module

# vérifié sur la documentation du 2026-12-11 et par téléchargement anonyme (200)
# https://opensky-network.org/data/aircraft et https://opensky-network.org/data/scientific
MODULE = "opensky_metadata"
WEB = "https://opensky-network.org/data/aircraft"
ARCHIVE = "https://s3.opensky-network.org/data-samples/metadata/aircraftDatabase.zip"
MAX_ZIP = 32 * 1024**2
MAX_CSV = 120 * 1024**2


@dataclass(frozen=True, slots=True)
class Aircraft:
    icao24: str
    registration: str
    manufacturer: str
    model: str
    typecode: str


@dataclass
class Snapshot:
    by_icao: dict[str, list[Aircraft]]
    by_registration: dict[str, list[Aircraft]]
    etag: str | None
    expires: float = 0


_snapshot: Snapshot | None = None
_refresh = asyncio.Lock()


def _index(content: bytearray, etag: str | None) -> Snapshot:
    by_icao, by_registration = defaultdict(list), defaultdict(list)
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        files = [entry for entry in archive.infolist() if entry.filename.lower().endswith(".csv")]
        if len(files) != 1 or files[0].file_size > MAX_CSV:
            raise ValueError("archive inattendue")
        with io.TextIOWrapper(archive.open(files[0]), encoding="utf-8-sig", errors="replace", newline="") as stream:
            rows = csv.DictReader(stream)
            fields = ("icao24", "registration", "manufacturername", "model", "typecode")
            if not set(fields).issubset(rows.fieldnames or []):
                raise ValueError("colonnes absentes")
            for row in rows:
                address, registration, manufacturer, model, typecode = ((row[f] or "").strip() for f in fields)
                if not ICAO24_RE.fullmatch(address):
                    continue
                aircraft = Aircraft(address.lower(), registration.upper(), manufacturer, model, typecode)
                by_icao[aircraft.icao24].append(aircraft)
                if aircraft.registration:
                    by_registration[aircraft.registration].append(aircraft)
    return Snapshot(by_icao, by_registration, etag)


async def find_aircraft(client: httpx.AsyncClient, value: str) -> list[Aircraft]:
    global _snapshot
    async with _refresh:
        if _snapshot is None or _snapshot.expires <= time.monotonic():
            headers = {"If-None-Match": _snapshot.etag} if _snapshot and _snapshot.etag else {}
            async with client.stream("GET", ARCHIVE, headers=headers, follow_redirects=False, timeout=15) as response:
                if response.status_code != 304 or _snapshot is None:
                    response.raise_for_status()
                    content = bytearray()
                    async for chunk in response.aiter_bytes():
                        if len(content) + len(chunk) > MAX_ZIP:
                            raise ValueError("archive trop volumineuse")
                        content.extend(chunk)
                    _snapshot = await asyncio.to_thread(_index, content, response.headers.get("etag"))
            _snapshot.expires = time.monotonic() + CACHE_TTL
        rows = (_snapshot.by_icao.get(value) if ICAO24_RE.fullmatch(value)
                else _snapshot.by_registration.get(value))
        return rows or []


@module(name=MODULE, inputs={InputType.AIRCRAFT}, timeout=45,
        description="OpenSky : immatriculation, adresse ICAO, constructeur et modèle (instantané public)")
async def run(query: Query, client: httpx.AsyncClient) -> list[Result]:
    result = info(MODULE, "OpenSky · Aéronefs", None, WEB, "opensky-network.org")
    result.evidence_url = ARCHIVE
    try:
        aircraft = await find_aircraft(client, query.value)
    except httpx.HTTPStatusError as exc:
        result.error = f"HTTP {exc.response.status_code}"
    except httpx.RequestError as exc:
        result.error = type(exc).__name__
    except (ValueError, zipfile.BadZipFile, csv.Error):
        result.error = "archive OpenSky invalide"
    else:
        result.exists, result.status_detail = bool(aircraft), "info"
        result.data = {"source": "Instantané OpenSky, actualisation suspendue",
                       "aéronefs": [{"icao24": a.icao24, "immatriculation": a.registration,
                                     "constructeur": a.manufacturer, "modèle": a.model, "type ICAO": a.typecode}
                                    for a in dict.fromkeys(aircraft)]}
    return [result]

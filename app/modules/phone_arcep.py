"""Téléphone (France et DOM) -> attribution de la tranche selon l'ARCEP (open data officiel, gratuit, sans clé).

Sources (CSV latin-1 séparés par « ; », vérifiées le 2026-12-01) :
- MAJNUM.csv : tranches de numéros attribuées (EZABPQM ; Tranche_Debut ; Tranche_Fin ; Mnémo ; Territoire ;
  Date_Attribution), environ 20 000 lignes ;
- identifiants_CE.csv : nom de l'opérateur pour chaque code (Mnémo).
Publiées sur https://extranet.arcep.fr/uploads/ (jeu « Ressources en numérotation » de data.gouv.fr).

Téléchargées au plus une fois par semaine dans data/arcep/ ; si le téléchargement échoue, l'ancienne copie
sert encore et la fiche le signale (« données du JJ/MM/AAAA »). Recherche par bisect sur les tranches triées.

Limite : la portabilité n'y figure pas. On obtient l'attributaire de la TRANCHE (opérateur d'origine),
pas forcément l'opérateur actuel. Un numéro hors de toute tranche n'est attribué à aucun opérateur :
il ne peut pas être en service (sauf données obsolètes).
"""
from __future__ import annotations

import asyncio
import bisect
import csv
import io
import json
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from email.utils import parsedate_to_datetime
from pathlib import Path

import httpx
import phonenumbers

from app.core.config import DATA_DIR
from app.core.http import PANDITE_UA
from app.core.models import InputType, Query, Result
from app.core.registry import module
from app.modules.phone_info import FR_PLAN_CODES, national_fr

BASE = "https://extranet.arcep.fr/uploads/"
FILES = {"majnum": "MAJNUM.csv", "ident": "identifiants_CE.csv"}
MAX_AGE = 7 * 24 * 3600
RETRY_AFTER = 3600  # après un échec de téléchargement, l'ancienne copie sert 1 h avant un nouvel essai
HEADERS = {"User-Agent": PANDITE_UA}
LABEL = "attributaire de la tranche, avant portabilité"

# Opérateurs de numéros d'application / cloud (numéro virtuel, souvent jetable) : liste tenue à la main
# d'après identifiants_CE.csv. Un tel numéro n'est pas « faux », mais rarement une ligne personnelle durable.
VIRTUAL_CODES = {
    "ONOF": "Onoff", "TWIL": "Twilio", "CLXN": "Sinch", "VONG": "Vonage", "NEMO": "Nexmo (Vonage)",
    "VOXB": "Voxbone", "DIDW": "DIDWW", "TEIR": "Telnyx", "MESS": "Bird (MessageBird)",
    "GGCF": "Google Cloud", "MSIO": "Microsoft (Teams)", "AIRC": "Aircall", "DLPD": "Dialpad", "LLEI": "Lleida.net",
}

arcep_dir: Path = DATA_DIR / "arcep"  # remplacé dans les tests
_lock = asyncio.Lock()


@dataclass(frozen=True)
class Tranche:
    start: int
    end: int
    length: int  # nombre de chiffres (10 pour un numéro classique, 4 pour un numéro court, 13-14 pour M2M)
    code: str
    territoire: str
    date: str


def _digits(value: str, ezabpqm: str) -> str | None:
    """Tranche écrite telle quelle, ou en notation scientifique (6,4466E+08) : zéros de tête rétablis d'après EZABPQM."""
    v = value.strip().replace(" ", "")
    if v.isdigit():
        return v
    try:
        n = int(Decimal(v.replace(",", ".")))
    except (InvalidOperation, ValueError):
        return None
    lead = len(ezabpqm) - len(ezabpqm.lstrip("0"))
    s = "0" * lead + str(n)
    return s if s.startswith(ezabpqm) else None


def parse_majnum(text: str) -> list[Tranche]:
    rows: list[Tranche] = []
    for rec in csv.reader(io.StringIO(text), delimiter=";"):
        if len(rec) < 6 or not rec[0].strip().isdigit():
            continue  # en-tête ou ligne vide
        ez = rec[0].strip()
        start, end = _digits(rec[1], ez), _digits(rec[2], ez)
        if not start or not end or len(start) != len(end):
            continue
        rows.append(Tranche(int(start), int(end), len(start), rec[3].strip(), rec[4].strip(), rec[5].strip()))
    rows.sort(key=lambda t: (t.length, t.start))
    return rows


def parse_operators(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for rec in csv.reader(io.StringIO(text), delimiter=";"):
        if len(rec) >= 2 and rec[1].strip() and rec[1] != "CODE_OPERATEUR":
            out[rec[1].strip()] = rec[0].strip()
    return out


class Index:
    def __init__(self, tranches: list[Tranche], operators: dict[str, str]):
        self.tranches = tranches
        self.keys = [(t.length, t.start) for t in tranches]
        self.operators = operators

    def lookup(self, national: str) -> Tranche | None:
        if not national.isdigit():
            return None
        key = (len(national), int(national))
        i = bisect.bisect_right(self.keys, key) - 1
        if i < 0:
            return None
        t = self.tranches[i]
        return t if t.length == key[0] and t.start <= key[1] <= t.end else None


def line_kind(national: str, code: str | None = None) -> str:
    """Type d'après le plan de numérotation français (et l'opérateur pour les numéros virtuels)."""
    if code in VIRTUAL_CODES:
        return "VoIP / virtuel (numéro d'application)"
    if len(national) != 10:
        return "numéro court ou spécial"
    p = national[:2]
    if p in ("06", "07"):
        return "mobile"
    if p in ("01", "02", "03", "04", "05"):
        return "fixe"
    if p == "09":
        return "fixe non géographique (box, VoIP)"
    if p == "08":
        return "numéro gratuit" if national[2] == "0" else "service à valeur ajoutée (surtaxé ou non)"
    return "inconnu"


# --- fichiers sur disque et cache mémoire ---
_cache: dict[str, object] = {"key": None, "index": None}


def _meta_path() -> Path:
    return arcep_dir / "meta.json"


def _read_meta() -> dict:
    try:
        return json.loads(_meta_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _fresh(path: Path) -> bool:
    return path.exists() and time.time() - path.stat().st_mtime < MAX_AGE


async def ensure_files(client: httpx.AsyncClient) -> tuple[dict, bool]:
    """Télécharge les fichiers absents ou de plus d'une semaine. Renvoie (méta, données périmées ?)."""
    async with _lock:
        arcep_dir.mkdir(parents=True, exist_ok=True)
        meta = _read_meta()
        stale = False
        for key, name in FILES.items():
            path = arcep_dir / name
            if _fresh(path):
                continue
            if path.exists() and time.time() - meta.get(f"{key}_failed_at", 0) < RETRY_AFTER:
                stale = stale or key == "majnum"  # échec récent : pas de nouvel essai à chaque recherche
                continue
            try:
                r = await client.get(BASE + name, timeout=25, headers=HEADERS, follow_redirects=True)
                r.raise_for_status()
                if b";" not in r.content[:500]:
                    raise ValueError("pas un CSV")
                tmp = path.with_suffix(".tmp")
                tmp.write_bytes(r.content)
                tmp.replace(path)
                meta[key] = {"downloaded_at": time.time(), "last_modified": r.headers.get("last-modified")}
            except (httpx.HTTPError, ValueError, OSError):
                meta[f"{key}_failed_at"] = time.time()
                if path.exists():
                    stale = stale or key == "majnum"  # on garde l'ancienne copie
                elif key == "majnum":
                    raise
                # sans identifiants_CE.csv, la fiche donne le code opérateur au lieu du nom
        _meta_path().write_text(json.dumps(meta), encoding="utf-8")
        return meta, stale


def load_index() -> Index:
    """Index en mémoire, relu seulement quand les fichiers changent."""
    majnum, ident = arcep_dir / FILES["majnum"], arcep_dir / FILES["ident"]
    key = (str(arcep_dir), majnum.stat().st_mtime,
           ident.stat().st_mtime if ident.exists() else None)
    if _cache["key"] != key:
        ops = parse_operators(ident.read_text(encoding="latin-1")) if ident.exists() else {}
        _cache["index"] = Index(parse_majnum(majnum.read_text(encoding="latin-1")), ops)
        _cache["key"] = key
    return _cache["index"]  # type: ignore[return-value]


def data_date(meta: dict) -> str:
    """Date des données ARCEP (en-tête Last-Modified, sinon date du téléchargement), au format JJ/MM/AAAA."""
    m = meta.get("majnum") or {}
    try:
        if m.get("last_modified"):
            return parsedate_to_datetime(m["last_modified"]).strftime("%d/%m/%Y")
    except (TypeError, ValueError):
        pass
    ts = m.get("downloaded_at")
    if ts is None:
        p = arcep_dir / FILES["majnum"]
        ts = p.stat().st_mtime if p.exists() else time.time()
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%d/%m/%Y")


def describe(index: Index, national: str, date: str) -> dict:
    """Fiche ARCEP d'un numéro national à 10 chiffres."""
    t = index.lookup(national)
    if t is None:
        return {
            "numero": national, "attribue": False, "type": line_kind(national),
            "alerte": f"Numéro non attribué selon l'ARCEP au {date} : aucune tranche ne le contient, il ne peut pas être en service",
            "donnees_du": date,
        }
    pad = t.length
    data = {
        "numero": national, "attribue": True,
        "operateur_attributaire": index.operators.get(t.code) or t.code,
        "code": t.code,
        "tranche": f"{t.start:0{pad}d} – {t.end:0{pad}d}",
        "date_attribution": t.date, "territoire": t.territoire,
        "type": line_kind(national, t.code),
        "virtuel": t.code in VIRTUAL_CODES,
        "note": f"Opérateur {LABEL} : le numéro a pu être porté chez un autre opérateur",
        "donnees_du": date,
    }
    if data["virtuel"]:
        data["alerte"] = (f"Numéro virtuel / d'application ({VIRTUAL_CODES[t.code]}) : souvent un second numéro "
                          "ou un numéro jetable, rarement une ligne personnelle durable")
    return data


@module(name="phone_arcep", inputs={InputType.PHONE}, timeout=40,
        description="Téléphone FR : opérateur attributaire de la tranche (ARCEP), non attribué, numéro virtuel")
async def run(query: Query, client: httpx.AsyncClient) -> list[Result]:
    if query.phone_country_code not in FR_PLAN_CODES:
        return []
    national = national_fr(phonenumbers.parse(query.value))
    if not national:
        return []
    base = dict(module="phone_arcep", platform="Attribution ARCEP", domain="arcep.fr", category="info",
                url="https://www.arcep.fr/la-regulation/grands-dossiers-thematiques-transverses/la-numerotation.html")
    try:
        meta, stale = await ensure_files(client)
        index = await asyncio.to_thread(load_index)
    except (httpx.HTTPError, ValueError, OSError) as e:
        return [Result(**base, exists=None, status_detail="network",
                       error=f"données ARCEP indisponibles ({type(e).__name__})")]
    data = describe(index, national, data_date(meta))
    if stale:
        data["donnees_perimees"] = f"téléchargement impossible : données ARCEP du {data['donnees_du']}"
    # exists=True = fiche disponible (category info, jamais un compte) ; le statut est dans data.attribue
    return [Result(**base, exists=True, data=data)]

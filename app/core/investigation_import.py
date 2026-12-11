"""Lecture bornée des exports PANDITE, sans extraction ni exécution de pièces."""
from __future__ import annotations

import io
import json
import math
import re
import stat
import zipfile
import zlib
from datetime import date
from typing import Annotated, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError, field_validator

from app.core.bundle_verify import MANIFEST, SUMS, verify_files
from app.core.models import Pivot, Result

MAX_UPLOAD = 16 * 1024 * 1024
MAX_EXPANDED = 64 * 1024 * 1024
MAX_FILES = 400

Text = Annotated[str, Field(max_length=20000)]
Short = Annotated[str, Field(max_length=1000)]
Kind = Literal["email", "username", "phone", "ip", "domain", "name", "company", "image"]


class ImportProblem(ValueError):
    def __init__(self, message, status=422):
        super().__init__(message)
        self.status = status


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class Target(Strict):
    value: Short
    type: Kind
    raw: Short | None = None
    keyword: Short | None = None
    phone_country_code: int | None = None
    phone_national: Short | None = None
    siren: Short | None = None
    siret: Short | None = None


class ImportedPivot(Pivot):
    model_config = Strict.model_config


class ImportedResult(Result):
    model_config = Strict.model_config
    pivots: list[ImportedPivot] = Field(default_factory=list)


class Review(Strict):
    verdict: Literal["validated", "false_positive"] | None = None
    reason: Short = ""
    note: Text = ""
    updated_at: float | None = None


class Capture(Strict):
    id: int
    url: Text | None = None
    final_url: Text | None = None
    status: int | None = None
    captured_at: Short | None = None
    png_sha256: Short | None = None
    html_sha256: Short | None = None


class Item(Strict):
    result: ImportedResult
    query: Target | None = None
    at: Short | None = None
    history_id: Annotated[int, Field(ge=1, le=2**63 - 1)] | None = None
    level: Short | None = None
    evidence: Text | None = None
    review: Review | None = None
    rejected_origin: bool = False
    captures: list[Capture] = Field(default_factory=list)


class SavedItem(Item):
    # FastAPI a déjà décodé le JSON, y compris les enums et dates sous forme de chaînes.
    model_config = ConfigDict(extra="forbid")
    result: Result
    query: Target | None = None


class Framing(Strict):
    mandate: Short = ""
    objective: Short = ""
    scope: Short = ""
    legal_basis: Annotated[str, Field(max_length=300)] = ""
    consent: Annotated[str, Field(max_length=500)] = ""
    recipient: Annotated[str, Field(max_length=300)] = ""
    end_date: str | None = None

    @field_validator("end_date")
    @classmethod
    def validate_date(cls, value):
        if value is not None and date.fromisoformat(value).isoformat() != value:
            raise ValueError("date invalide")
        return value


class Meta(Strict):
    case: Text = ""
    question: Text = ""
    client: Text = ""
    analyst: Text = ""
    analysis: Text = ""
    reco: Text = ""
    summary: Text = ""
    summaryAuto: Text = ""
    summaryAi: bool = False
    analysisAi: bool = False
    classification: Text = Field("", alias="class")


class ReportMeta(Meta):
    notes: Text = ""
    framing: Framing = Field(default_factory=Framing)


class Report(Strict):
    generated_at: Short
    meta: ReportMeta
    rows: list[Item] = Field(max_length=20000)


class Module(Strict):
    name: Short
    status: Short
    elapsed: float | None = None


class LaunchedPivot(ImportedPivot):
    status: Short | None = None
    error: Short | None = None
    counts: dict[str, int] = Field(default_factory=dict)


class Search(Strict):
    generated_at: Short
    query: Target
    results: list[ImportedResult] = Field(max_length=20000)
    modules: list[Module | str] = Field(default_factory=list)
    reviews: dict[str, Review] = Field(default_factory=dict)
    pivots: list[LaunchedPivot] = Field(default_factory=list)
    proposed_pivots: list[ImportedPivot] = Field(default_factory=list)
    interrupted: bool = False
    incomplete: list[Short] = Field(default_factory=list)


class Version(Strict):
    at: Short
    framing: Framing


class Delivery(Strict):
    at: Short
    sha256: Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
    redacted: bool
    files: int
    recipient: Short = ""
    items_to_review: list[Short] = Field(default_factory=list)


class BundleDossier(Strict):
    notes: Text = ""
    framing: Framing = Field(default_factory=Framing)
    framing_versions: list[Version] = Field(default_factory=list, max_length=200)
    reviews: dict[str, Review] = Field(default_factory=dict)
    items_to_review: list[Short] = Field(default_factory=list)
    previous_deliveries: list[Delivery] = Field(default_factory=list, max_length=50)
    report: Report | None = None


class AuditRequest(Strict):
    method: Short
    url: Text
    at: Short | None = None
    status: int | None = None
    location: Text | None = None
    final_url: Text | None = None
    error: Short | None = None
    ms: int | None = None
    redirect: bool = False
    final_status: int | None = None


class AuditEntry(Strict):
    module: Short
    version: Short
    input: Target | None = None
    started_at: Short
    duration: float
    status: Short
    error: Text | None = None
    causes: dict[str, int] = Field(default_factory=dict)
    results: dict[str, int] = Field(default_factory=dict)
    requests: list[AuditRequest] = Field(default_factory=list, max_length=60)
    requests_total: int = 0
    cache_hits: int = 0


class CaptureInfo(Strict):
    url: Text | None = None
    final_url: Text | None = None
    status: int | None = None
    title: Text | None = None
    captured_at: Short | None = None
    method: Short | None = None
    browser: Short | None = None
    truncated: bool | None = None
    blocked_hosts: list[Short] | None = None
    result_key: Short | None = None
    png_sha256: Short
    html_sha256: Short


class Journal(Strict):
    id: int | str
    query: Short | None = None
    type: Kind | None = None
    target: Target | None = None
    started_at: Short | float | None = None
    duration: float | None = None
    journal: list[AuditEntry] = Field(max_length=2000)


def _clean_data(value, depth=0):
    if depth > 30:
        raise ValueError("objet trop imbriqué")
    if isinstance(value, dict):
        return {k: _clean_data(v, depth + 1) for k, v in value.items()
                if k not in {"__proto__", "constructor", "prototype"}}
    if isinstance(value, list):
        return [_clean_data(v, depth + 1) for v in value]
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("nombre non fini")
    return value


def _items(rows, source_reviews, source_keys=None):
    entries, reviews = [], {}
    for row in rows:
        result = row.result.model_dump(mode="json")
        data = _clean_data(result["data"])
        identifier = uuid4().hex
        old_key = data.get("_key")
        review = row.review
        if isinstance(old_key, str):
            review = review or source_reviews.get(old_key)
            if source_keys is not None:
                source_keys[old_key] = identifier
        for key in ("_id", "_group", "_key"):
            data.pop(key, None)
        data.update(_id=identifier, _key=identifier)
        result["data"] = data
        result["ancestor_keys"] = []
        for pivot in result["pivots"]:
            pivot["ancestor_keys"] = []
        item = {"result": result, "query": row.query.model_dump(mode="json", exclude_none=True) if row.query else None,
                "at": row.at, "level": row.level, "evidence": row.evidence}
        entries.append(("id:" + identifier, item))
        if review:
            reviews[identifier] = review.model_dump(mode="json")
    return {"items": entries, "reviews": reviews}


def _report(report, reviews=None, source_keys=None):
    meta = report.meta.model_dump(mode="json", by_alias=True, exclude_unset=True)
    return {**_items(report.rows, reviews or {}, source_keys), "notes": meta.pop("notes", ""),
            "framing": meta.pop("framing", {}), "meta": meta}


def _read_zip(raw):
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            members = archive.infolist()
            if len(members) > MAX_FILES or sum(m.file_size for m in members) > MAX_EXPANDED:
                raise ImportProblem("Paquet ZIP trop volumineux (64 Mio décompressés et 400 fichiers maximum).", 413)
            files = {}
            total = 0
            for member in members:
                name = member.orig_filename
                mode = stat.S_IFMT(member.external_attr >> 16)
                if (name != member.filename or name in files or name.startswith("/") or re.match(r"^[A-Za-z]:", name)
                        or "\\" in name or any(part in {"", ".", ".."} for part in name.split("/"))
                        or mode not in {0, stat.S_IFREG} or member.flag_bits & 1
                        or member.compress_type not in {zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED}
                        or any(ord(char) < 32 for char in name)):
                    raise ImportProblem("Paquet ZIP altéré ou interdit. Chemin, lien ou fichier non autorisé.")
                with archive.open(member) as file:
                    content = file.read(MAX_EXPANDED - total + 1)
                total += len(content)
                if total > MAX_EXPANDED:
                    raise ImportProblem("Paquet ZIP trop volumineux après décompression.", 413)
                files[name] = content
            problems, _ = verify_files(files, files.pop(SUMS))
            if problems:
                raise ImportProblem("Paquet ZIP altéré ou incomplet. Le manifeste ou les empreintes SHA-256 divergent.")
    except ImportProblem:
        raise
    except (zipfile.BadZipFile, RuntimeError, ValueError, KeyError, NotImplementedError, OSError, EOFError, zlib.error):
        raise ImportProblem("Paquet ZIP altéré ou illisible. La vérification a échoué.") from None
    return files


def _bundle(raw):
    files = _read_zip(raw)
    dossier = BundleDossier.model_validate_json(files["dossier.json"])
    source_keys = {}
    content = _report(dossier.report, dossier.reviews, source_keys) if dossier.report else {}
    content.update(dossier.model_dump(mode="json", exclude={"report", "reviews", "items_to_review",
                                                           "previous_deliveries"}, exclude_unset=True))
    content["deliveries"] = [d.model_dump(mode="json", exclude={"items_to_review"}) for d in dossier.previous_deliveries]
    journals = []
    for path, data in files.items():
        if re.fullmatch(r"journal/recherche-[0-9]+\.json", path):
            entry = Journal.model_validate_json(data).model_dump(mode="json", exclude_none=True)
            entry["id"] = uuid4().hex
            entry["target"] = entry.get("target") or {"type": entry.pop("type", ""), "value": entry.pop("query", "")}
            journals.append(_clean_data(entry))
    content["journals"] = journals
    shots = []
    for capture in json.loads(files[MANIFEST])["captures"]:
        png = capture["png"]
        match = re.fullmatch(r"(captures/capture-[0-9]+)\.png", png)
        if not match or capture["html"] != match[1] + ".html":
            continue
        meta = CaptureInfo.model_validate_json(files[match[1] + ".json"]).model_dump(mode="json")
        if any(meta[field] != capture[field] for field in ("png_sha256", "html_sha256")):
            raise ImportProblem("Paquet ZIP altéré. Les empreintes des captures divergent.")
        key = source_keys.get(meta.get("result_key"), uuid4().hex)
        shots.append((key, {**meta, "imported": True}, files[png], files[capture["html"]]))
    return content, shots


def load_import(raw):
    if len(raw) > MAX_UPLOAD:
        raise ImportProblem("Fichier trop volumineux (16 Mio maximum).", 413)
    try:
        if raw.startswith(b"PK"):
            return _bundle(raw)
        export = TypeAdapter(Report | Search).validate_json(bytes(raw))
        if isinstance(export, Report):
            return _report(export), []
        return _items((Item.model_construct(result=r, query=export.query, review=None, at=export.generated_at,
                                            level=None, evidence=None) for r in export.results), export.reviews), []
    except ImportProblem:
        raise
    except (ValidationError, ValueError, TypeError, KeyError, RecursionError, OverflowError):
        raise ImportProblem("Le contenu ne correspond pas à un export PANDITE valide.") from None

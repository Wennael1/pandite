"""Preuve et dossier : journal d'audit, comparaison de recherches, relecture, cadrage, exports, captures, remise.

Tout est rangé par session (cookie du navigateur), effacé par DELETE /api/me et par la purge périodique.
Aucune de ces routes ne contacte un site, sauf la capture de preuve, lancée explicitement par le visiteur.
"""
from __future__ import annotations

import re
from datetime import date, datetime, timezone
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Path, Query, Request, Response
from pydantic import BaseModel, Field, model_validator

from app.core import capture, exports, store
from app.core.models import Query as SearchQuery, Result
from app.core.observations import compare

router = APIRouter(prefix="/api")
HistoryId = Annotated[int, Path(ge=1, le=2**63 - 1)]


async def _history(request: Request, history_id: int) -> dict:
    found = await store.history_get(request.state.session.sid, history_id)
    if found is None:
        raise HTTPException(404, "Recherche introuvable dans votre historique.")
    return found


@router.get("/history/{history_id}/journal")
async def history_journal(history_id: HistoryId, request: Request):
    """Journal d'audit d'une recherche : une entrée par exécution de module (vague 1 et relances)."""
    h = await _history(request, history_id)
    return {"id": h["id"], "query": h["query"], "type": h["type"], "started_at": h["started_at"],
            "duration": h["duration"], "journal": h["audit"]}


@router.get("/history/compare")
async def history_compare(request: Request, old: Annotated[int, Query(ge=1, le=2**63 - 1)],
                          new: Annotated[int, Query(ge=1, le=2**63 - 1)]):
    """Compare deux recherches de l'historique (ancienne -> récente) : apparus, disparus, changés…"""
    a, b = await _history(request, old), await _history(request, new)
    if a["started_at"] > b["started_at"]:
        a, b = b, a
    brief = lambda h: {k: h[k] for k in ("id", "query", "type", "started_at", "duration")}  # noqa: E731
    return {"old": brief(a), "new": brief(b), **compare(a["observations"], b["observations"])}


# ---------- relecture : validé / faux positif avec motif, note par résultat ----------

class Review(BaseModel):
    key: str = Field(min_length=1, max_length=500)  # clé stable du résultat (observations.observation_key)
    verdict: Literal["validated", "false_positive"] | None = None
    reason: str = Field("", max_length=500)
    note: str = Field("", max_length=5000)

    @model_validator(mode="after")
    def reason_required(self):
        self.reason, self.note = self.reason.strip(), self.note.strip()
        if self.verdict and not self.reason:
            raise ValueError("indiquez le motif de la décision (ce qui la fonde)")
        return self


@router.get("/reviews")
async def reviews(request: Request):
    return await store.reviews_list(request.state.session.sid)


@router.put("/reviews")
async def review_put(body: Review, request: Request):
    saved = await store.review_set(request.state.session.sid, body.key, body.verdict, body.reason, body.note)
    return {"key": body.key, "review": saved}


# ---------- dossier : notes et fiche de cadrage ----------

class Framing(BaseModel):
    objective: str = Field("", max_length=1000)  # ce que l'enquête cherche à établir
    legal_basis: str = Field("", max_length=300)  # ex. consentement, intérêt légitime, exercice CTF
    consent: str = Field("", max_length=500)  # comment et quand l'accord a été donné
    recipient: str = Field("", max_length=300)  # à qui le rapport est remis
    end_date: date | None = None  # au-delà, le dossier n'a plus lieu d'être conservé


class Dossier(BaseModel):
    notes: str = Field("", max_length=20000)
    framing: Framing = Field(default_factory=Framing)


@router.get("/dossier")
async def dossier(request: Request):
    data = await store.dossier_get(request.state.session.sid)
    out = Dossier.model_validate({k: v for k, v in data.items() if k in ("notes", "framing")}).model_dump(mode="json")
    out["expired"] = bool(out["framing"]["end_date"]) and out["framing"]["end_date"] < date.today().isoformat()
    return out


@router.put("/dossier")
async def dossier_put(body: Dossier, request: Request):
    await store.dossier_save(request.state.session.sid, body.model_dump(mode="json"))
    return {"ok": True}


@router.delete("/dossier")
async def dossier_delete(request: Request):
    """« Nouvelle analyse » : notes, cadrage et relectures du dossier sont effacés."""
    await store.dossier_delete(request.state.session.sid)
    return Response(status_code=204)


# ---------- exports : CSV et Obsidian ----------

class ExportBody(BaseModel):
    """Résultats tels qu'affichés (déjà expurgés par l'interface si demandé) et leurs relectures."""
    query: SearchQuery | None = None
    results: list[Result] = Field(default_factory=list, max_length=20000)
    reviews: dict[str, dict] = Field(default_factory=dict)
    notes: str = Field("", max_length=20000)
    redacted: bool = False


def attachment(stem: str, ext: str) -> dict[str, str]:
    """En-tête de téléchargement : nom ASCII sûr (cible incluse seulement hors export expurgé)."""
    safe = re.sub(r"[^\w.@+-]", "_", stem, flags=re.ASCII)[:80] or "resultats"
    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    return {"Content-Disposition": f'attachment; filename="osint-{safe}-{day}.{ext}"'}


def _stem(body: ExportBody) -> str:
    return "expurge" if body.redacted or not body.query else body.query.value


@router.post("/export/csv")
async def export_csv(body: ExportBody):
    return Response(exports.to_csv(body.query, body.results, body.reviews), media_type="text/csv; charset=utf-8",
                    headers=attachment(_stem(body), "csv"))


@router.post("/export/obsidian")
async def export_obsidian(body: ExportBody):
    data = exports.obsidian_vault(body.query, body.results, body.reviews, body.notes)
    return Response(data, media_type="application/zip", headers=attachment(_stem(body) + "-obsidian", "zip"))


# ---------- capture de preuve à la demande ----------

class CaptureRequest(BaseModel):
    url: str = Field(min_length=8, max_length=2000)
    result_key: str = Field("", max_length=500)


@router.get("/captures")
async def captures(request: Request):
    return {"available": capture.available(), "items": await store.captures_list(request.state.session.sid)}


@router.post("/captures")
async def capture_create(body: CaptureRequest, request: Request):
    """Capture une page publique choisie par le visiteur (PNG + HTML, SHA-256, heure UTC)."""
    try:
        shot = await capture.capture(body.url)
    except capture.CaptureUnavailable as e:
        raise HTTPException(503, str(e))
    except capture.CaptureRefused as e:
        raise HTTPException(422, str(e))
    except Exception as e:  # page injoignable, délai dépassé…
        raise HTTPException(502, f"capture impossible ({type(e).__name__})")
    png, html = shot.pop("png"), shot.pop("html")
    saved = await store.capture_add(request.state.session.sid, body.result_key, shot, png, html)
    if saved is None:
        raise HTTPException(409, f"{store.MAX_CAPTURES} captures au plus par dossier : supprimez-en avant d'en ajouter.")
    return saved


@router.get("/captures/{capture_id}/{kind}")
async def capture_download(capture_id: HistoryId, kind: Literal["png", "html"], request: Request):
    found = await store.capture_file(request.state.session.sid, capture_id, kind)
    if found is None:
        raise HTTPException(404, "Capture introuvable.")
    meta, data = found
    headers = {"X-Content-SHA256": meta[f"{kind}_sha256"], "Content-Security-Policy": "sandbox"}
    if kind == "html":  # jamais affiché depuis l'origine de PANDITE : téléchargé tel quel
        headers["Content-Disposition"] = f'attachment; filename="capture-{capture_id}.html"'
        return Response(data, media_type="application/octet-stream", headers=headers)
    return Response(data, media_type="image/png", headers=headers)


@router.delete("/captures/{capture_id}")
async def capture_remove(capture_id: HistoryId, request: Request):
    if not await store.capture_delete(request.state.session.sid, capture_id):
        raise HTTPException(404, "Capture introuvable.")
    return Response(status_code=204)

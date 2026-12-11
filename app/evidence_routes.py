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

import asyncio
import logging

from app.core import bundle, capture, exports, report_pdf, store
from app.core import investigation_storage as inv
from app.core.models import Query as SearchQuery, Result
from app.core.observations import compare

router = APIRouter(prefix="/api")
HistoryId = Annotated[int, Path(ge=1, le=2**63 - 1)]
DossierRef = Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")]


def _named_dossier(sid, dossier_id):
    with store._connect() as con:
        row = inv.dossier_row(con, sid, dossier_id)
    if row is None:
        raise HTTPException(404, "Dossier introuvable.")
    return inv.dossier_value(row)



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
    if old == new:
        raise HTTPException(422, "Choisissez deux recherches distinctes.")
    if (a["type"], a["query"].casefold()) != (b["type"], b["query"].casefold()):
        raise HTTPException(422, "Choisissez deux recherches portant sur la même cible et le même type.")
    def scope(row):
        params = row["relaunch"] or {}
        return params.get("keyword"), params.get("mode", "simple"), set(params.get("modules") or ())
    scope_changed = scope(a) != scope(b)
    if a["started_at"] > b["started_at"]:
        a, b = b, a
    brief = lambda h: {k: h[k] for k in ("id", "query", "type", "started_at", "duration")}  # noqa: E731
    return {"old": brief(a), "new": brief(b), "scope_changed": scope_changed, **compare(a["observations"], b["observations"])}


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
    mandate: str = Field("", max_length=1000)
    objective: str = Field("", max_length=1000)  # ce que l'enquête cherche à établir
    scope: str = Field("", max_length=1000)
    legal_basis: str = Field("", max_length=300)  # ex. consentement, intérêt légitime, exercice CTF
    consent: str = Field("", max_length=500)  # comment et quand l'accord a été donné
    recipient: str = Field("", max_length=300)  # à qui le rapport est remis
    end_date: date | None = None  # au-delà, le dossier n'a plus lieu d'être conservé


class Dossier(BaseModel):
    notes: str = Field("", max_length=20000)
    framing: Framing = Field(default_factory=Framing)


@router.get("/dossier")
async def dossier(request: Request):
    sid = request.state.session.sid
    data = await store.dossier_get(sid)
    out = Dossier.model_validate({k: v for k, v in data.items() if k in ("notes", "framing")}).model_dump(mode="json")
    out["expired"] = bool(out["framing"]["end_date"]) and out["framing"]["end_date"] < date.today().isoformat()
    out["framing_versions"] = data.get("framing_versions", [])
    rejections = rejected_keys(await store.reviews_list(sid))
    out["deliveries"] = [delivery_summary(d, rejections) for d in data.get("deliveries", [])]
    return out


@router.put("/dossier")
async def dossier_put(body: Dossier, request: Request):
    sid = request.state.session.sid
    saved = await store.dossier_save(sid, body.model_dump(mode="json", exclude_unset=True))
    return {"ok": True, "framing_versions": saved.get("framing_versions", [])}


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
    dossier_id: DossierRef | None = None
    history_id: Annotated[int, Field(ge=1, le=2**63 - 1)] | None = None


@router.get("/captures")
async def captures(request: Request, dossier_id: Annotated[str | None, Query(pattern=r"^[a-f0-9]{32}$")] = None):
    try:
        items = await store.captures_list(request.state.session.sid, dossier_id)
    except inv.MissingDossier:
        raise HTTPException(404, "Dossier introuvable.") from None
    return {"available": capture.available(), "items": items}


@router.post("/captures")
async def capture_create(body: CaptureRequest, request: Request):
    """Capture une page publique choisie par le visiteur (PNG + HTML, SHA-256, heure UTC)."""
    sid = request.state.session.sid
    if body.dossier_id is not None:
        await store.run(_named_dossier, sid, body.dossier_id)
    if body.history_id is not None:
        await _history(request, body.history_id)
    try:
        shot = await capture.capture(body.url)
    except capture.CaptureUnavailable as e:
        raise HTTPException(503, str(e))
    except capture.CaptureRefused as e:
        raise HTTPException(422, str(e))
    except Exception as e:  # page injoignable, délai dépassé…
        raise HTTPException(502, f"capture impossible ({type(e).__name__})")
    png, html = shot.pop("png"), shot.pop("html")
    try:
        saved = await store.capture_add(sid, body.result_key, shot, png, html, body.dossier_id, body.history_id)
    except inv.MissingDossier:
        raise HTTPException(404, "Dossier introuvable.") from None
    except inv.MissingHistory:
        raise HTTPException(404, "Recherche introuvable dans votre historique.") from None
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


# ---------- paquet de remise (ZIP vérifiable hors ligne) ----------

ResultKey = Annotated[str, Field(min_length=1, max_length=500)]


class DeliveredItem(BaseModel):
    key: ResultKey
    ancestor_keys: list[ResultKey] = Field(default_factory=list, max_length=100)


def rejected_keys(reviews: dict) -> set[str]:
    return {key for key, review in reviews.items() if review.get("verdict") == "false_positive"}


def items_to_review(items: list[dict], rejected: set[str]) -> list[str]:
    return sorted({item["key"] for item in items
                   if item["key"] in rejected or rejected.intersection(item.get("ancestor_keys", []))})


def delivery_summary(delivery: dict, rejected: set[str]) -> dict:
    return {**{k: v for k, v in delivery.items() if k not in {"items", "history_ids"}},
            "items_to_review": items_to_review(delivery.get("items", []), rejected)}


class BundleRequest(BaseModel):
    report_html: str = Field(max_length=report_pdf.MAX_HTML)  # rapport fabriqué par l'interface
    report_md: str = Field(max_length=4_000_000)
    title: str = Field("", max_length=200)
    classification: str = Field("", max_length=100)
    redacted: bool = False
    history_ids: list[Annotated[int, Field(ge=1, le=2**63 - 1)]] = Field(default_factory=list, max_length=200)
    capture_ids: list[Annotated[int, Field(ge=1, le=2**63 - 1)]] = Field(default_factory=list, max_length=50)
    items: list[DeliveredItem] = Field(default_factory=list, max_length=2000)
    # version expurgée seulement : journaux et dossier déjà masqués par l'interface
    journals: list[dict] = Field(default_factory=list, max_length=200)
    dossier: dict = Field(default_factory=dict)
    dossier_id: DossierRef | None = None
    dossier_report: dict | None = None


def _utc(ts: float | None) -> str | None:
    return datetime.fromtimestamp(ts, timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z") if ts else None


async def _report_files(b: bundle.Bundle, body: BundleRequest) -> None:
    pdf = None
    if report_pdf.available():
        try:
            pdf = await asyncio.wait_for(report_pdf.html_to_pdf(body.report_html, body.title, body.classification), 60)
        except Exception:
            logging.getLogger(__name__).exception("échec du PDF du paquet de remise")
    if pdf:
        b.add("rapport.pdf", pdf, "rapport (PDF)")
    else:
        b.add("rapport.html", body.report_html.encode("utf-8"), "rapport (HTML, PDF indisponible)")
    b.add("rapport.md", body.report_md.encode("utf-8"), "rapport (Markdown)")


@router.post("/bundle")
async def make_bundle(body: BundleRequest, request: Request):
    """Paquet de remise : rapport, captures choisies, journaux d'audit, dossier, manifeste SHA-256."""
    sid = request.state.session.sid
    b = bundle.Bundle()
    generated_at = bundle.utc_now()
    dossier = (await store.run(_named_dossier, sid, body.dossier_id)
               if body.dossier_id else await store.dossier_get(sid))
    items = [item.model_dump() for item in body.items]
    try:
        await _report_files(b, body)
        if body.redacted:  # partage : rien qui ne soit passé par l'expurgation de l'interface, aucune capture
            for n, j in enumerate(body.journals, 1):
                b.add(f"journal/recherche-{n:02d}.json", bundle._json(j), "journal d'audit (expurgé)")
            b.add("dossier.json", bundle._json({**body.dossier, **(
                {"report": body.dossier_report} if body.dossier_report else {})}), "dossier (expurgé)")
        else:
            for n, j in enumerate(body.journals, 1):
                b.add(f"journal/recherche-{2**63 + n}.json", bundle._json(j), "journal d’audit importé")
            for hid in dict.fromkeys(body.history_ids):
                h = await store.history_get(sid, hid)
                if h is None:
                    raise HTTPException(404, f"Recherche {hid} introuvable dans votre historique.")
                b.add(f"journal/recherche-{hid}.json", bundle._json({
                    "id": h["id"], "query": h["query"], "type": h["type"], "started_at": _utc(h["started_at"]),
                    "duration": h["duration"], "journal": h["audit"]}), "journal d'audit")
            for cid in dict.fromkeys(body.capture_ids):
                png, html = (await store.capture_file(sid, cid, "png", body.dossier_id, scoped=True),
                             await store.capture_file(sid, cid, "html", body.dossier_id, scoped=True))
                if png is None or html is None:
                    raise HTTPException(404, f"Capture {cid} introuvable.")
                b.add_capture(png[0], png[1], html[1])
                items.append({"key": png[0]["result_key"]})
            reviews = dossier.get("reviews", {}) if body.dossier_id else await store.reviews_list(sid)
            rejected = rejected_keys(reviews)
            b.add("dossier.json", bundle._json({
                "framing": dossier.get("framing", {}), "framing_versions": dossier.get("framing_versions", []),
                "notes": dossier.get("notes", ""), "reviews": reviews, "items_to_review": items_to_review(items, rejected),
                **({"report": body.dossier_report} if body.dossier_report else {}),
                "previous_deliveries": [delivery_summary(d, rejected) for d in dossier.get("deliveries", [])]}),
                "dossier")
        data, fingerprint = b.build(generated_at=generated_at, redacted=body.redacted,
                                    tool_version=await asyncio.to_thread(bundle.tool_version))
    except ValueError as e:
        raise HTTPException(413, str(e))
    # traçabilité des remises : quand, quelle empreinte, quelle version (gardé avec le dossier)
    delivery = {"at": generated_at, "sha256": fingerprint, "redacted": body.redacted, "files": len(b.files) + 1,
                "recipient": (dossier.get("framing") or {}).get("recipient", ""), "items": items}
    if body.dossier_id:
        delivery["history_ids"] = body.history_ids
        try:
            await store._write(_record_delivery, sid, body.dossier_id, delivery)
        except inv.MissingHistory:
            raise HTTPException(404, "Recherche introuvable dans votre historique.") from None
        except inv.QuotaExceeded as exc:
            raise HTTPException(409, str(exc)) from exc
    else:
        await store.dossier_save(sid, {}, delivery=delivery)
    headers = {**attachment("expurge" if body.redacted else "remise", "zip"), "X-Bundle-SHA256": fingerprint,
               "Access-Control-Expose-Headers": "X-Bundle-SHA256"}
    return Response(data, media_type="application/zip", headers=headers)


def _record_delivery(sid, dossier_id, delivery):
    with store._connect() as con:
        con.execute("BEGIN IMMEDIATE")
        row = inv.dossier_row(con, sid, dossier_id)
        if row is None:
            raise HTTPException(404, "Dossier introuvable.")
        data = inv.unseal(row[1])
        data["deliveries"] = [*data.get("deliveries", []), delivery][-50:]
        inv.write_dossier(con, sid, dossier_id, data)

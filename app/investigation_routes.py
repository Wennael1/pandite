"""Dossiers d'enquête et import, isolés par session."""
from __future__ import annotations

import json
import time
from typing import Annotated

from fastapi import APIRouter, HTTPException, Path, Request, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from app.core import investigation_storage as inv, store
from app.core.investigation_import import ImportProblem, SavedItem, Meta, MAX_UPLOAD, load_import
from app.evidence_routes import Framing, Review, delivery_summary, rejected_keys

router = APIRouter(prefix="/api/dossiers")
DossierId = Annotated[str, Path(pattern=r"^[a-f0-9]{32}$")]


class StrictBody(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Name(StrictBody):
    name: str = Field(min_length=1, max_length=100)

    @field_validator("name", mode="before")
    @classmethod
    def clean_name(cls, value):
        return value.strip() if isinstance(value, str) else value


class Update(StrictBody):
    name: Annotated[str, Field(min_length=1, max_length=100)] | None = None
    archived: bool | None = None
    items: list[tuple[str, SavedItem]] | None = Field(default=None, max_length=20000)
    meta: Meta | None = None
    notes: str | None = Field(default=None, max_length=20000)
    framing: Framing | None = None
    review: Review | None = None
    review_history_id: Annotated[int, Field(ge=1, le=2**63 - 1)] | None = None

    _clean_name = field_validator("name", mode="before")(Name.clean_name)


class Migration(StrictBody):
    items: str | None = Field(default=None, max_length=inv.MAX_DOSSIER_BYTES)
    meta: str | None = Field(default=None, max_length=inv.MAX_DOSSIER_BYTES)


def sid_of(request):
    return request.state.session.sid


def not_found():
    return HTTPException(404, "Dossier introuvable.")


def _describe(value):
    reviews = value.get("reviews", {})
    return {**{k: v for k, v in value.items() if k != "review_history"}, "history_ids": sorted(inv.linked_history_ids(value)),
            "deliveries": [delivery_summary(d, rejected_keys(reviews)) for d in value.get("deliveries", [])]}


def _list(sid):
    with store._connect() as con:
        con.execute("BEGIN")
        active = inv.active_id(con, sid)
        result = []
        for dossier_id, summary, archived_at in con.execute(
            "SELECT id, summary, archived_at FROM investigations "
            "WHERE sid=? ORDER BY archived_at IS NOT NULL, updated_at DESC, id", (sid,)
        ):
            result.append({"id": dossier_id, **inv.unseal(summary), "archived": archived_at is not None})
    return {"active_id": active, "items": result}


@router.get("")
async def list_dossiers(request: Request):
    return await store.run(_list, sid_of(request))


def _get(sid, dossier_id):
    with store._connect() as con:
        result = inv.dossier_value(inv.dossier_row(con, sid, dossier_id))
    if result is None:
        raise not_found()
    return _describe(result)


@router.get("/{dossier_id}")
async def get_dossier(dossier_id: DossierId, request: Request):
    return await store.run(_get, sid_of(request), dossier_id)


async def _write(operation, *args):
    try:
        return await store._write(operation, *args)
    except inv.QuotaExceeded as exc:
        raise HTTPException(409, str(exc)) from exc
    except inv.MissingHistory as exc:
        raise HTTPException(404, "Recherche introuvable dans votre historique.") from exc


def _create(sid, name):
    with store._connect() as con:
        con.execute("BEGIN IMMEDIATE")
        return {"id": inv.new_dossier(con, sid, name)}


@router.post("", status_code=201)
async def create_dossier(body: Name, request: Request):
    return await _write(_create, sid_of(request), body.name)


def _legacy_items(raw):
    try:
        values = json.loads(raw or "[]")
        if not isinstance(values, list):
            return []
    except (ValueError, RecursionError):
        return []
    items = {}
    for pair in values[:20000]:
        if not isinstance(pair, list) or len(pair) != 2 or not isinstance(pair[0], str):
            continue
        try:
            items[pair[0]] = SavedItem.model_validate_json(json.dumps(pair[1], allow_nan=False)).model_dump(mode="json", exclude_unset=True)
        except (ValidationError, ValueError, RecursionError):
            continue
    return list(items.items())


def _legacy_meta(raw):
    try:
        return Meta.model_validate_json(raw or "{}").model_dump(mode="json", exclude_unset=True, by_alias=True)
    except (ValueError, RecursionError):
        return {}


def _migrate(sid, body):
    with store._connect() as con:
        con.execute("BEGIN IMMEDIATE")
        state = con.execute("SELECT migrated FROM investigation_preferences WHERE sid=?", (sid,)).fetchone()
        if state and state[0]:
            return {"migrated": True, "active_id": inv.active_id(con, sid)}
        previous = store._dossier_data(con.execute("SELECT data_json, updated_at FROM dossier WHERE sid=?",
                                                   (sid,)).fetchone())
        previous.pop("updated_at", None)
        previous["reviews"] = store._legacy_reviews(con, sid)
        items, meta = _legacy_items(body.items), _legacy_meta(body.meta)
        active = inv.active_id(con, sid)
        if items or meta or any(previous.values()) or not active:
            active = inv.new_dossier(con, sid, "Dossier 1", {**previous, "items": items, "meta": meta},
                                     importing_legacy=True)
        con.execute("DELETE FROM dossier WHERE sid=?", (sid,))
        con.execute("DELETE FROM reviews WHERE sid=?", (sid,))
        con.execute("UPDATE captures SET dossier_id=? WHERE sid=? AND dossier_id IS NULL", (active, sid))
        con.execute("INSERT INTO investigation_preferences (sid, migrated) VALUES (?, 1) "
                    "ON CONFLICT(sid) DO UPDATE SET migrated=1", (sid,))
        return {"migrated": True, "active_id": active}


@router.post("/migration")
async def migrate_dossier(body: Migration, request: Request):
    return await _write(_migrate, sid_of(request), body)


def _update(sid, dossier_id, changes):
    with store._connect() as con:
        con.execute("BEGIN IMMEDIATE")
        previous = inv.dossier_value(inv.dossier_row(con, sid, dossier_id))
        if previous is None:
            raise not_found()
        for key in ("id", "updated_at", "archived"):
            previous.pop(key)
        if "notes" in changes and changes["notes"] != previous.get("notes", ""):
            changes["notes_updated_at"] = time.time() if changes["notes"] else None
        archived = changes.pop("archived", None)
        review = changes.pop("review", None)
        review_history_id = changes.pop("review_history_id", None)
        if review is not None:
            key = review.pop("key")
            reviews = previous.setdefault("reviews", {})
            links = previous.setdefault("review_history", {})
            if any(review.values()):
                reviews[key] = {**review, "updated_at": time.time()}
                if review_history_id is not None:
                    links[key] = review_history_id
            else:
                reviews.pop(key, None)
                links.pop(key, None)
        if "framing" in changes:
            old = previous.get("framing", {})
            changes["framing"] = {**old, **changes["framing"]}
            if {k: v for k, v in old.items() if v} != {k: v for k, v in changes["framing"].items() if v}:
                changes["framing_versions"] = [*previous.get("framing_versions", []),
                                               store._framing_version(changes["framing"], time.time())][-200:]
        inv.write_dossier(con, sid, dossier_id, {**previous, **changes})
        if archived is not None:
            con.execute("UPDATE investigations SET archived_at=CASE WHEN ? THEN COALESCE(archived_at, ?) ELSE NULL END "
                        "WHERE sid=? AND id=?", (archived, time.time(), sid, dossier_id))
            if archived and inv.active_id(con, sid) == dossier_id:
                inv.set_active(con, sid, None)
        return _describe(inv.dossier_value(inv.dossier_row(con, sid, dossier_id)))


@router.patch("/{dossier_id}")
async def update_dossier(dossier_id: DossierId, body: Update, request: Request):
    return await _write(_update, sid_of(request), dossier_id, body.model_dump(mode="json", by_alias=True,
                                                                              exclude_unset=True,
                                                                              exclude={k for k in body.model_fields_set
                                                                                       if getattr(body, k) is None}))


def _activate(sid, dossier_id):
    with store._connect() as con:
        con.execute("BEGIN IMMEDIATE")
        row = inv.dossier_row(con, sid, dossier_id)
        if row is None:
            raise not_found()
        if row[3] is not None:
            raise HTTPException(409, "Restaurez le dossier archivé pour le réactiver.")
        inv.set_active(con, sid, dossier_id)
        return _describe(inv.dossier_value(row))


@router.put("/{dossier_id}/active")
async def activate_dossier(dossier_id: DossierId, request: Request):
    return await _write(_activate, sid_of(request), dossier_id)


def _delete(sid, dossier_id, clear):
    with store._connect() as con:
        con.execute("BEGIN IMMEDIATE")
        row = inv.dossier_row(con, sid, dossier_id)
        if row is None:
            raise not_found()
        con.execute("DELETE FROM captures WHERE sid=? AND dossier_id=?", (sid, dossier_id))
        if clear:
            inv.write_dossier(con, sid, dossier_id, {"name": inv.dossier_value(row)["name"]})
        else:
            con.execute("DELETE FROM investigations WHERE sid=? AND id=?", (sid, dossier_id))


@router.delete("/{dossier_id}", status_code=204)
@router.delete("/{dossier_id}/content", status_code=204)
async def delete_dossier(dossier_id: DossierId, request: Request):
    await _write(_delete, sid_of(request), dossier_id, request.url.path.endswith("/content"))
    return Response(status_code=204)


def _merge_import(previous, content):
    for key in ("items", "journals", "framing_versions", "deliveries"):
        if key in content:
            previous[key] = [*previous.get(key, []), *content[key]]
    if content.get("notes"):
        previous["notes"] = "\n\n".join(filter(None, (previous.get("notes"), content["notes"])))
        previous.pop("notes_updated_at", None)
    for key in ("framing", "meta"):
        if key in content:
            previous[key] = {**content[key], **{k: v for k, v in previous.get(key, {}).items() if v}}
    if "reviews" in content:
        previous["reviews"] = {**previous.get("reviews", {}), **content["reviews"]}
    if len(previous.get("notes", "")) > 20000 or len(previous.get("items", [])) > 20000:
        raise inv.QuotaExceeded("L’import dépasse la capacité du dossier.")
    return previous


def _import(sid, dossier_id, raw):
    content, shots = load_import(raw)
    with store._connect() as con:
        con.execute("BEGIN IMMEDIATE")
        count = con.execute("SELECT COUNT(*) FROM captures WHERE sid=?", (sid,)).fetchone()[0]
        if shots and count + len(shots) > store.MAX_CAPTURES:
            raise inv.QuotaExceeded(f"L’import dépasse le quota de {store.MAX_CAPTURES} captures par session.")
        if dossier_id is None:
            dossier_id = inv.new_dossier(con, sid, "Dossier importé", content)
        else:
            row = inv.dossier_row(con, sid, dossier_id)
            if row is None:
                raise not_found()
            inv.write_dossier(con, sid, dossier_id, _merge_import(inv.unseal(row[1]), content))
        for key, meta, png, html in shots:
            store._insert_capture(con, sid, key, meta, png, html, dossier_id)
    return {"id": dossier_id}


@router.post("/import", status_code=201)
async def import_new_dossier(request: Request):
    return await _receive_import(request, None)


@router.post("/{dossier_id}/import", status_code=201)
async def import_existing_dossier(dossier_id: DossierId, request: Request):
    return await _receive_import(request, dossier_id)


async def _receive_import(request, dossier_id):
    sid = sid_of(request)
    if dossier_id is not None:
        await store.run(_get, sid, dossier_id)
    raw = bytearray()
    async for chunk in request.stream():
        if len(raw) + len(chunk) > MAX_UPLOAD:
            raise HTTPException(413, "Fichier trop volumineux (16 Mio maximum).")
        raw.extend(chunk)
    try:
        return await _write(_import, sid, dossier_id, raw)
    except ImportProblem as exc:
        raise HTTPException(exc.status, str(exc)) from exc

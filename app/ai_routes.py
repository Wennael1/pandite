"""Configuration par session et envois IA après confirmation explicite."""

import hmac
import json
from hashlib import sha256
from secrets import token_urlsafe

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ValidationError

from app.core import ai, store
from app.core.sessions import Session

router = APIRouter(prefix="/api/ai")


async def _body(request: Request, schema: type[BaseModel], limit: int, message: str):
    # Des erreurs de validation génériques évitent de réafficher une clé ou des résultats.
    raw = bytearray()
    async for chunk in request.stream():
        if len(raw) + len(chunk) > limit:
            raise HTTPException(413, "La demande est trop volumineuse.")
        raw.extend(chunk)
    try:
        return schema.model_validate_json(raw)
    except ValidationError:
        raise HTTPException(422, message) from None


_PROMPT_VERSION = json.dumps([ai.PROMPTS, ai.TEST_TEXT], ensure_ascii=False, sort_keys=True).encode()


def _revision(saved: dict) -> str:
    return sha256(saved["revision"].encode() + _PROMPT_VERSION).hexdigest()


def _public(saved: dict | None) -> dict:
    if not saved:
        return {"configuration": None}
    configuration = {key: saved[key] for key in ("provider", "model", "base_url")}
    return {"configuration": {**configuration, "revision": _revision(saved)},
            "key_set": bool(saved.get("api_key")), "prompts": ai.PROMPTS,
            "test_content": ai.TEST_TEXT, "max_content": ai.MAX_CONTENT}


@router.get("/config")
async def get_config(request: Request):
    return _public(request.state.session.ai_configuration())


@router.put("/config")
async def save_config(request: Request):
    body = await _body(request, ai.Configuration, 8192, "Configuration IA invalide.")
    session: Session = request.state.session
    saved = session.ai_configuration() or {}
    model = body.model.strip()
    if not model or not model.isprintable():
        raise HTTPException(422, "Renseignez un nom de modèle valide.")
    try:
        base_url = ai.compatible_base_url(body.base_url) if body.provider == "compatible" else ""
    except ai.AIError as exc:
        raise HTTPException(exc.status, str(exc)) from None
    key = body.api_key.get_secret_value().strip() if body.api_key else ""
    if not key and body.provider == saved.get("provider") and base_url == saved.get("base_url"):
        key = saved.get("api_key", "")
    if key and (len(key) > 2000 or not key.isascii() or not key.isprintable()):
        raise HTTPException(422, "La clé API est invalide.")
    if not key and body.provider != "compatible":
        raise HTTPException(422, "Renseignez la clé API du fournisseur.")
    updated = {"provider": body.provider, "model": model, "base_url": base_url,
               "api_key": key, "revision": token_urlsafe(24)}
    session.set_ai_configuration(updated)
    return _public(updated)


@router.delete("/config", status_code=204)
async def delete_config(request: Request):
    request.state.session.set_ai_configuration(None)
    return Response(status_code=204)


@router.get("/audit")
async def get_audit(request: Request):
    return await store.ai_audit_list(request.state.session.sid)


async def _send(session: Session, revision: str, action: ai.Action, content: str, redacted: bool) -> str:
    saved = session.ai_configuration()
    if not saved:
        raise HTTPException(409, "Configurez l’Assistant IA dans Mes comptes.")
    if not hmac.compare_digest(_revision(saved).encode(), revision.encode()):
        raise HTTPException(409, "La configuration a changé. Rouvrez l’aperçu avant d’envoyer.")
    config = ai.Configuration.model_validate({key: value for key, value in saved.items() if key != "revision"})
    await store.ai_audit_add(session.sid, ai.audit_entry(config, action, content, redacted))
    try:
        return await ai.complete(config, action, content)
    except ai.AIError as exc:
        raise HTTPException(exc.status, str(exc)) from None


@router.post("/test")
async def test_connection(request: Request):
    body = await _body(request, ai.Send, 2048, "Confirmez l’envoi du message de test.")
    await _send(request.state.session, body.revision, "test", ai.TEST_TEXT, False)
    return {"ok": True}


@router.post("/analyze")
async def analyze(request: Request):
    body = await _body(request, ai.Analysis, 128_000, "Confirmez l’envoi d’un résumé IA de taille autorisée.")
    try:
        ai.Summary.model_validate_json(body.content)
    except ValidationError:
        raise HTTPException(422, "Le résumé des résultats est invalide.") from None
    text = await _send(request.state.session, body.revision, body.action, body.content, body.redacted)
    try:
        return ai.suggestion(body.action, text)
    except ai.AIError as exc:
        raise HTTPException(exc.status, str(exc)) from None

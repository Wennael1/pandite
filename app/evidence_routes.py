"""Preuve et dossier : journal d'audit, comparaison de recherches, relecture, cadrage, exports, captures, remise.

Tout est rangé par session (cookie du navigateur), effacé par DELETE /api/me et par la purge périodique.
Aucune de ces routes ne contacte un site, sauf la capture de preuve, lancée explicitement par le visiteur.
"""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, HTTPException, Path, Request

from app.core import store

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

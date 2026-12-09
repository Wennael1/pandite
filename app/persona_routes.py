"""Fiches fictives générées localement et suivi par session."""
from datetime import date
from secrets import choice, token_hex
from typing import Annotated

from fastapi import APIRouter, HTTPException, Path, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from app.core import store

router = APIRouter(prefix="/api/personas")
PersonaId = Annotated[int, Path(ge=1, le=2**63 - 1)]


class Tracking(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    objective: str = Field(min_length=1, max_length=500)
    investigation: str = Field(default="", max_length=160)
    end_date: date


class JournalEntry(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    action: str = Field(min_length=1, max_length=500)


def fictional_profile() -> dict:
    place = choice(("Nébuleuse de Papier", "Lune Cartonnée", "Planète en Origami"))
    role = choice(("Archiviste des nuages", "Cartographe des rêves", "Bibliothécaire des comètes"))
    first_interest = choice(("Botanique imaginaire", "Cartes de mondes inventés", "Constellations de papier"))
    second_interest = choice(("Météo des rêves", "Bestiaires de brume", "Minéraux de carton"))
    return {
        "name": f"FICTIF · {role} de la {place}",
        "username": f"FICTIF{token_hex(5)[:9]}",
        "bio": f"FICTIF · Compile des récits inventés sur la {place}.",
        "interests": [f"FICTIF · {interest}" for interest in (first_interest, second_interest)],
    }


@router.get("")
async def list_personas(request: Request):
    return await store.personas_list(request.state.session.sid)


@router.post("", status_code=201)
async def create_persona(body: Tracking, request: Request):
    return await store.persona_add(request.state.session.sid, fictional_profile(), body.objective,
                                   body.investigation, body.end_date.isoformat())


@router.get("/{persona_id}")
async def read_persona(persona_id: PersonaId, request: Request):
    persona = await store.persona_get(request.state.session.sid, persona_id)
    if persona is None:
        raise HTTPException(404, "Persona introuvable.")
    return persona


@router.put("/{persona_id}")
async def update_persona(persona_id: PersonaId, body: Tracking, request: Request):
    updated = await store.persona_update(request.state.session.sid, persona_id, body.objective,
                                         body.investigation, body.end_date.isoformat())
    if updated is None:
        raise HTTPException(404, "Persona introuvable.")
    return updated


@router.post("/{persona_id}/journal", status_code=201)
async def append_journal(persona_id: PersonaId, body: JournalEntry, request: Request):
    updated = await store.persona_log(request.state.session.sid, persona_id, body.action)
    if updated is None:
        raise HTTPException(404, "Persona introuvable.")
    return updated


@router.delete("/{persona_id}", status_code=204)
async def delete_persona(persona_id: PersonaId, request: Request):
    if not await store.persona_delete(request.state.session.sid, persona_id):
        raise HTTPException(404, "Persona introuvable.")
    return Response(status_code=204)

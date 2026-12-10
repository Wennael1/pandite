"""Personas v2 : identité fictive complète, réutilisable sur plusieurs enquêtes, assistant de mise en place.

Interdits (CLAUDE.md, décision du propriétaire) : création automatique de mail ou de compte, CAPTCHA / SMS,
numéros jetables, numéros officiels (sécurité sociale, pièce d'identité, carte, IBAN), photo ou visage,
engagement actif. Les modèles ci-dessous refusent tout champ non prévu (extra="forbid").
"""
from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Path, Request, Response
from pydantic import BaseModel, ConfigDict, Field, HttpUrl

from app.core import persona_gen, store

router = APIRouter(prefix="/api/personas")
PersonaId = Annotated[int, Path(ge=1, le=2**63 - 1)]
Short = Annotated[str, Field(max_length=200)]
Text = Annotated[str, Field(max_length=2000)]

# étapes de l'assistant « Monter un sock puppet » (clés stables, textes dans personas.js)
CHECKLIST = ("vm", "browser", "network", "locale", "identity", "mailbox", "phone", "password_manager",
             "accounts", "aging", "consistency", "separation", "exposure")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Profile(_Strict):
    country: Literal[tuple(persona_gen.COUNTRIES)]  # type: ignore[valid-type]
    country_label: Short = ""
    language: Short = ""
    timezone: Short = ""
    gender: Literal["f", "m"]
    first_name: Annotated[str, Field(min_length=1, max_length=80)]
    last_name: Annotated[str, Field(min_length=1, max_length=80)]
    birth_date: date
    age: int = Field(default=0, ge=0, le=120)
    city: Short = ""
    job: Short = ""
    studies: Short = ""
    background: Text = ""
    interests: list[Short] = Field(default_factory=list, max_length=12)
    bio: Text = ""
    usernames: list[Short] = Field(default_factory=list, max_length=12)
    email_suggestions: list[Short] = Field(default_factory=list, max_length=12)
    password: Short = ""


class Account(_Strict):
    platform: Annotated[str, Field(min_length=1, max_length=80)]
    handle: Short = ""
    url: HttpUrl | Literal[""] = ""
    created: date | None = None
    state: Literal["à créer", "actif", "suspendu", "banni", "supprimé"] = "à créer"


class Persona(_Strict):
    profile: Profile
    email_created: Short = ""  # l'adresse que l'utilisateur a créée lui-même, à la main
    accounts: list[Account] = Field(default_factory=list, max_length=60)
    investigations: list[Short] = Field(default_factory=list, max_length=60)
    checklist: dict[Literal[CHECKLIST], bool] = Field(default_factory=dict)  # type: ignore[valid-type]
    notes: Annotated[str, Field(max_length=10000)] = ""
    review_date: date | None = None
    status: Literal["actif", "en pause", "retiré"] = "actif"

    def stored(self) -> dict:
        return {**self.model_dump(mode="json"), "version": 2}


class GenerateRequest(_Strict):
    country: Literal[tuple(persona_gen.COUNTRIES)] = "FR"  # type: ignore[valid-type]
    keep: dict[str, str | list[str]] = Field(default_factory=dict)


class JournalEntry(_Strict):
    action: Annotated[str, Field(min_length=1, max_length=500)]


@router.get("/countries")
async def countries():
    return [{"code": code, "label": c["label"]} for code, c in persona_gen.COUNTRIES.items()]


@router.post("/generate")
async def generate(body: GenerateRequest):
    """Identité proposée, non enregistrée ; `keep` garde les champs déjà choisis."""
    keep = {k: v for k, v in body.keep.items() if k in persona_gen.FIELDS}
    list_fields = {"interests", "usernames", "email_suggestions"}
    for field, value in keep.items():
        limit = 2000 if field in {"background", "bio"} else 200
        if field in list_fields:
            if not isinstance(value, list) or len(value) > 12 or any(not v.strip() or len(v) > limit for v in value):
                raise HTTPException(422, f"Liste de valeurs invalide pour le champ {field}.")
        elif not isinstance(value, str) or len(value) > limit:
            raise HTTPException(422, f"Valeur invalide pour le champ {field}.")
    return persona_gen.generate(body.country, keep)


@router.get("")
async def list_personas(request: Request):
    return await store.personas_list(request.state.session.sid)


@router.post("", status_code=201)
async def create_persona(body: Persona, request: Request):
    return await store.persona_add(request.state.session.sid, body.stored())


@router.get("/{persona_id}")
async def read_persona(persona_id: PersonaId, request: Request):
    persona = await store.persona_get(request.state.session.sid, persona_id)
    if persona is None:
        raise HTTPException(404, "Persona introuvable.")
    return persona


@router.put("/{persona_id}")
async def update_persona(persona_id: PersonaId, body: Persona, request: Request):
    updated = await store.persona_save(request.state.session.sid, persona_id, body.stored())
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

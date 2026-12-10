"""Constructeur de requêtes publiques et recherche manuelle SearXNG."""
from __future__ import annotations

import asyncio
import re
from datetime import date
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from app.core.inputs import DOMAIN_RE, PHONE_CHARS_RE, parse_input
from app.core.models import InputType, Query
from app.core.tasks import cancel_and_wait
from app.modules import searxng_dorks as dorks

router = APIRouter(prefix="/api/dorks")

FILE_TYPES = ("pdf", "doc", "docx", "xls", "xlsx", "ppt", "pptx", "odt", "ods", "odp")
PUBLIC_PATH = re.compile(r"[\w./-]+")
SENSITIVE_PATH = re.compile(
    r"(?:^|[./_ -])(?:admin|dashboard|debug|login|config|settings|env|bak|sql|"
    r"log|passwd|secret|backup|cgi-bin)(?:$|[./_ -])"
)


class DorkRequest(BaseModel):
    type: Literal[InputType.USERNAME, InputType.NAME, InputType.EMAIL, InputType.PHONE, InputType.DOMAIN]
    target: str = Field(max_length=320)
    template: int | None = Field(default=None, ge=0)
    exact: bool = True
    site: str = Field(default="", max_length=253)
    title: str = Field(default="", max_length=100)
    path: str = Field(default="", max_length=100)
    filetype: str = Field(default="", max_length=5)
    exclusions: str = Field(default="", max_length=160)
    after: date | None = None
    before: date | None = None
    search: bool = False


@router.get("")
async def catalog():
    return {
        "templates": {kind: [label for label, _ in templates] for kind, templates in dorks.TEMPLATES.items()},
        "filetypes": FILE_TYPES,
        "searxng": bool(dorks.configured_url()),
    }


def _build(form: DorkRequest, query: Query) -> str:
    if query.type not in dorks.TEMPLATES:
        raise ValueError("Choisissez un pseudo, un nom, un email, un téléphone ou un domaine.")
    if query.keyword:
        raise ValueError("Saisissez le nom seul. Affinez la recherche avec les opérateurs.")
    template = "{phrase}"
    if form.template is not None:
        templates = dorks.TEMPLATES[query.type]
        if form.template >= len(templates):
            raise ValueError("Modèle inconnu pour ce type de cible.")
        template = templates[form.template][1]
    parts = [dorks.expression(query, template, exact=form.exact)]
    if site := form.site.strip().lower():
        if not DOMAIN_RE.fullmatch(site):
            raise ValueError("Indiquez un domaine sans URL dans le champ site:.")
        parts.append(f"site:{dorks.public_site(site)}")
    if title := form.title.strip():
        dorks.public_term(title)
        if title.lower() == "index of" or SENSITIVE_PATH.search(dorks.normalize(title)):
            raise ValueError("Ce titre sort du périmètre de la recherche de présence publique.")
        parts.append(f'intitle:"{title}"')
    if path := form.path.strip():
        if not PUBLIC_PATH.fullmatch(path) or SENSITIVE_PATH.search(dorks.normalize(path)):
            raise ValueError("Indiquez un fragment d’URL publique dans le champ inurl:.")
        dorks.public_term(path.replace("/", " "))
        parts.append(f"inurl:{path}")
    if form.filetype:
        if form.filetype not in FILE_TYPES:
            raise ValueError("Choisissez un format de document public.")
        parts.append(f"filetype:{form.filetype}")
    for value in form.exclusions.split(","):
        if term := value.strip():
            parts.append(f'-"{dorks.public_term(term)}"')
    if form.after and form.before and form.after > form.before:
        raise ValueError("La date de début doit précéder la date de fin.")
    if form.after:
        parts.append(f"after:{form.after.isoformat()}")
    if form.before:
        parts.append(f"before:{form.before.isoformat()}")
    return " ".join(parts)


@router.post("")
async def build_or_search(form: DorkRequest, request: Request):
    try:
        if form.type is InputType.PHONE and not PHONE_CHARS_RE.fullmatch(form.target.strip()):
            raise ValueError("Saisissez uniquement un numéro de téléphone.")
        query = parse_input(form.target, form.type)
        expression = _build(form, query)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc

    if not form.search:
        return {"query": expression}
    if not dorks.configured_url():
        raise HTTPException(503, dorks.NOT_CONFIGURED)
    async def wait_for_disconnect():
        while (await request.receive())["type"] != "http.disconnect":
            continue

    search = asyncio.create_task(dorks.search(request.app.state.client, query, [expression]))
    disconnect = asyncio.create_task(wait_for_disconnect())
    try:
        async with asyncio.timeout(9):
            done, _ = await asyncio.wait((search, disconnect), return_when=asyncio.FIRST_COMPLETED)
            if search not in done:
                raise HTTPException(499, "Recherche annulée.")
            return {"query": expression, "results": search.result()}
    except TimeoutError as exc:
        raise HTTPException(504, "Délai de réponse de SearXNG dépassé.") from exc
    finally:
        await cancel_and_wait(search, disconnect)

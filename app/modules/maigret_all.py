"""Pseudo : Maigret sur tous les sites actifs de sa base (mode avancé, plusieurs minutes).

Mêmes garde-fous que maigret_mod.py (liste noire, pseudo dans l'URL, résumé unique).
Désactivé par défaut : à demander explicitement.
"""
from __future__ import annotations

import httpx

from app.core.models import InputType, Query, Result
from app.core.registry import module
from app.modules.maigret_mod import scan


@module(name="maigret_all", inputs={InputType.USERNAME}, timeout=240, enabled=False,
        description="Maigret, tous les sites actifs de la base (mode avancé, plus lent)")
async def run(query: Query, client: httpx.AsyncClient) -> list[Result]:
    return await scan(query, "maigret_all", None, deadline=220, connections=50)

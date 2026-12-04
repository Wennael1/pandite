"""Exécution parallèle des modules avec timeout individuel."""
from __future__ import annotations

import asyncio
import logging
from typing import AsyncIterator

import httpx

from app.core.models import Query, Result
from app.core.registry import ModuleSpec

log = logging.getLogger(__name__)


async def run_module(spec: ModuleSpec, query: Query, client: httpx.AsyncClient) -> list[Result]:
    try:
        return await asyncio.wait_for(spec.func(query, client), spec.timeout)
    except asyncio.TimeoutError:
        return [Result(module=spec.name, platform=spec.name, exists=None, error=f"timeout ({spec.timeout:g}s)")]
    except Exception as e:  # un module en échec ne doit pas faire tomber la recherche
        log.exception("échec du module %s", spec.name)
        return [Result(module=spec.name, platform=spec.name, exists=None, error=f"{type(e).__name__}: {e}")]


async def iter_modules(
    query: Query, specs: list[ModuleSpec], client: httpx.AsyncClient
) -> AsyncIterator[tuple[ModuleSpec, list[Result], float]]:
    """Rend (module, résultats, durée) au fur et à mesure que chaque module termine."""
    loop = asyncio.get_running_loop()
    t0 = loop.time()

    async def timed(spec: ModuleSpec):
        res = await run_module(spec, query, client)
        return spec, res, loop.time() - t0

    tasks = [asyncio.ensure_future(timed(s)) for s in specs]
    try:
        for fut in asyncio.as_completed(tasks):
            yield await fut
    finally:  # client déconnecté : on arrête les modules restants
        for t in tasks:
            t.cancel()


async def run_all(query: Query, specs: list[ModuleSpec], client: httpx.AsyncClient) -> list[Result]:
    batches = await asyncio.gather(*(run_module(s, query, client) for s in specs))
    return [r for batch in batches for r in batch]

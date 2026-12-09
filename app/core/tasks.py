"""Sous-tâches d'un module : limite de temps, annulation garantie, exceptions conservées.

Sans annulation explicite, les sous-tâches d'un module annulé (délai du runner, navigateur fermé)
continuaient de tourner et chargeaient la recherche suivante (74 tâches user-scanner mesurées).
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any, Awaitable, Hashable

from anyio import CancelScope


@dataclass
class Outcome:
    key: Hashable
    value: Any = None
    error: BaseException | None = None  # exception levée par la sous-tâche
    timed_out: bool = False  # pas terminée avant la limite


async def run_bounded(coros: dict[Hashable, Awaitable], deadline: float) -> list[Outcome]:
    """Lance toutes les coroutines, attend au plus `deadline` secondes, annule le reste dans tous les cas."""
    tasks = {asyncio.ensure_future(c): k for k, c in coros.items()}
    try:
        done, pending = await asyncio.wait(tasks, timeout=deadline) if tasks else (set(), set())
        out = []
        for t in done:
            if t.cancelled():
                out.append(Outcome(tasks[t], timed_out=True))
            elif t.exception() is not None:
                out.append(Outcome(tasks[t], error=t.exception()))
            else:
                out.append(Outcome(tasks[t], value=t.result()))
        out += [Outcome(tasks[t], timed_out=True) for t in pending]
        return out
    finally:
        await cancel_and_wait(*tasks)


async def cancel_and_wait(*tasks: asyncio.Future) -> None:
    """Attend aussi la libération des ressources par les tâches annulées."""
    for task in tasks:
        if not task.done():
            task.cancel()
    with CancelScope(shield=True):
        await asyncio.gather(*tasks, return_exceptions=True)

"""Consultation des rapports passifs avec la clé de la session."""
from __future__ import annotations

import hashlib
from collections.abc import Callable

import httpx

from app.core import store
from app.core.models import Result
from app.core.sessions import current_session

CACHE_TTL = 24 * 3600


async def fetch_report(
    client: httpx.AsyncClient, result: Result, header: str, parse: Callable[[dict], dict],
    *, daily_limit: int | None = None,
) -> list[Result]:
    name = result.module
    session = current_session()
    key = session.key(name) if session else None
    if not key:
        result.url = f"/comptes#{name}"
        result.status_detail = "action_required"
        result.data = {"action": "login_required", "_action_message": "clé requise", "_action_label": "Ajouter une clé"}
        return [result]

    def invalid_key() -> list[Result]:
        result.url = f"/comptes#{name}"
        result.status_detail = "action_required"
        result.error = "clé invalide"
        result.data = {"action": "login_required", "_action_label": "Modifier la clé"}
        return [result]

    if not all(" " < char <= "~" for char in key):
        return invalid_key()
    fingerprint = hashlib.sha256(key.encode()).hexdigest()
    cache_key = f"{fingerprint}:{result.evidence_url}"
    cached = await store.cache_get(name, cache_key)
    if cached is not None:
        result.exists, result.data = True, cached
        return [result]

    if daily_limit and not await store.take_quota(f"{name}:{fingerprint}", daily_limit, CACHE_TTL):
        result.status_detail, result.error = "quota", "quota journalier atteint"
        return [result]

    response = await client.get(result.evidence_url, headers={header: key, "Accept": "application/json"},
                                timeout=10, follow_redirects=False)
    if response.status_code in (401, 403):
        return invalid_key()
    if response.status_code == 429:
        result.status_detail, result.error = "quota", "quota atteint"
        return [result]
    response.raise_for_status()
    try:
        result.data = parse(response.json())
    except (ValueError, KeyError, TypeError, AttributeError):
        result.error = f"réponse {result.platform} invalide"
        return [result]
    result.exists = True
    await store.cache_set(name, cache_key, result.data, CACHE_TTL)
    return [result]

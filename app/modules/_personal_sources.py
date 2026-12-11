"""Commun aux consultations utilisant des identifiants personnels."""
from __future__ import annotations

import hashlib
from collections.abc import Awaitable, Callable

import httpx

from app.core import store
from app.core.keyed_report import CACHE_TTL
from app.core.models import Result
from app.core.sessions import current_session


def personal_key(account: str) -> str | None:
    session = current_session()
    return session.key(account) if session else None


def key_required(result: Result, account: str, invalid: bool = False) -> Result:
    result.status_detail = "action_required"
    result.url = f"/comptes#{account}"
    result.data = {"action": "login_required", "_action_message": "clé requise",
                   "_action_label": "Modifier la clé" if invalid else "Ajouter une clé"}
    if invalid:
        result.error = "identifiants refusés"
    return result


class CredentialsError(ValueError):
    pass


async def access_token(client: httpx.AsyncClient, url: str, credential: str, *, basic: bool) -> str:
    client_id, _, secret = credential.partition(":")
    if not client_id or not secret:
        raise CredentialsError()
    data = {"grant_type": "client_credentials"}
    auth = None
    if basic:
        auth = httpx.BasicAuth(client_id, secret)
    else:
        data.update(client_id=client_id, client_secret=secret)
    response = await client.post(url, data=data, auth=auth, follow_redirects=False, timeout=8)
    if response.status_code in (400, 401, 403):
        raise CredentialsError()
    response.raise_for_status()
    token = response.json()["access_token"]
    if not isinstance(token, str) or not token or any(not " " < char <= "~" for char in token):
        raise ValueError("jeton invalide")
    return token


async def consult(result: Result, account: str, key: str, cache_target: str, limit: int, period: int,
                  fetch: Callable[[], Awaitable[dict | None]], *, per_key: bool = False) -> Result:
    fingerprint = hashlib.sha256(key.encode()).hexdigest()
    cache_key = f"{fingerprint}:{cache_target}"
    cached = await store.cache_get(result.module, cache_key)
    if cached is None:
        quota_key = f"{account}:{fingerprint}" if per_key else account
        if not await store.take_quota(quota_key, limit, period):
            result.status_detail, result.error = "quota", "quota local atteint"
            return result
        try:
            data = await fetch()
        except CredentialsError:
            return key_required(result, account, invalid=True)
        except httpx.HTTPStatusError as exc:
            code = exc.response.status_code
            if code == 401:
                return key_required(result, account, invalid=True)
            if code == 429 or "quota" in exc.response.headers.get("X-Rejection-Reason", "").lower():
                result.status_detail, result.error = "quota", "quota atteint"
            else:
                result.error = f"HTTP {code}"
            return result
        except httpx.RequestError as exc:
            result.error = type(exc).__name__
            return result
        except (ValueError, KeyError, TypeError, AttributeError):
            result.error = f"réponse {result.platform} invalide"
            return result
        cached = {"exists": data is not None, "data": data or {}}
        await store.cache_set(result.module, cache_key, cached, CACHE_TTL)
    result.exists, result.data = cached["exists"], cached["data"]
    result.status_detail = "info"
    return result

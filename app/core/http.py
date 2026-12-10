"""Réglages HTTP communs au processus.

Contexte SSL partagé : chaque `httpx.AsyncClient()` créé sans `verify` recharge sinon tout le magasin de
certificats (~0,3 s de CPU sous Python 3.14 / OpenSSL 3), et ce dans la boucle asyncio. user-scanner crée un
client par site testé (~140) : la boucle restait bloquée ~37 s, tous les modules dépassaient leur délai
(mesuré le 2026-11-30 par le débat multi-agents). Le patch est global au processus, pas limité à une
recherche, pour éviter toute course entre modules concurrents.
"""
from __future__ import annotations

import asyncio
import ssl
import time
from email.utils import parsedate_to_datetime

import httpx

# User-Agent des appels d'API publiques (identifie l'outil, pas l'utilisateur)
PANDITE_UA = "pandite (recherche personnelle)"

_installed = False
SSL_CONTEXT: ssl.SSLContext | None = None


def install_shared_ssl_context() -> ssl.SSLContext:
    """Idempotent. Les clients qui fixent eux-mêmes `verify` (False, chemin, contexte) ou `cert` ne changent pas."""
    global _installed, SSL_CONTEXT
    if _installed:
        return SSL_CONTEXT  # type: ignore[return-value]
    SSL_CONTEXT = httpx.create_ssl_context()
    for cls in (httpx.AsyncClient, httpx.Client):
        original = cls.__init__

        def __init__(self, *args, _original=original, **kwargs):
            if kwargs.get("verify", True) is True and "cert" not in kwargs:
                kwargs["verify"] = SSL_CONTEXT
            _original(self, *args, **kwargs)

        cls.__init__ = __init__  # type: ignore[method-assign]
    _installed = True
    return SSL_CONTEXT


# attente maximale acceptée sur un Retry-After : au-delà, la réponse 429 est rendue telle quelle (quota)
MAX_RETRY_AFTER = 10.0


def retry_after_seconds(value: str | None, now: float | None = None) -> float | None:
    """Délai demandé par l'en-tête Retry-After (secondes ou date HTTP), None s'il est absent ou illisible."""
    if not value:
        return None
    value = value.strip()
    if value.isdigit():
        return float(value)
    try:
        when = parsedate_to_datetime(value)
    except (TypeError, ValueError, IndexError):
        return None
    if when is None or when.tzinfo is None:
        return None
    return max(0.0, when.timestamp() - (time.time() if now is None else now))


async def get_with_retry(client: httpx.AsyncClient, url: str, *, timeout: float = 7, **kwargs) -> httpx.Response:
    """GET avec une nouvelle tentative sur délai dépassé, erreur de connexion ou erreur serveur (5xx).

    Pour les sources clés (Gravatar, LastPass) : un échec passager faisait perdre les relances de pseudos.
    Une réponse 429 (ou 503) avec Retry-After est respectée : on attend le délai demandé s'il est court
    (MAX_RETRY_AFTER), sinon on rend la réponse sans insister.
    """
    for attempt in range(2):
        try:
            r = await client.get(url, timeout=timeout, **kwargs)
        except (httpx.TimeoutException, httpx.ConnectError):
            if attempt:
                raise
            continue
        if attempt:
            return r
        if r.status_code in (429, 503) and "retry-after" in r.headers:
            delay = retry_after_seconds(r.headers.get("retry-after"))
            if delay is None or delay > MAX_RETRY_AFTER:
                return r
            await asyncio.sleep(delay)
            continue
        if r.status_code == 429 or r.status_code < 500:
            return r
    raise AssertionError("inaccessible")

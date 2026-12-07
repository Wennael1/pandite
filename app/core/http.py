"""Réglages HTTP communs au processus.

Contexte SSL partagé : chaque `httpx.AsyncClient()` créé sans `verify` recharge sinon tout le magasin de
certificats (~0,3 s de CPU sous Python 3.14 / OpenSSL 3), et ce dans la boucle asyncio. user-scanner crée un
client par site testé (~140) : la boucle restait bloquée ~37 s, tous les modules dépassaient leur délai
(mesuré le 2026-11-30 par le débat multi-agents). Le patch est global au processus, pas limité à une
recherche, pour éviter toute course entre modules concurrents.
"""
from __future__ import annotations

import ssl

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


async def get_with_retry(client: httpx.AsyncClient, url: str, *, timeout: float = 7, **kwargs) -> httpx.Response:
    """GET avec une nouvelle tentative sur délai dépassé, erreur de connexion ou erreur serveur (5xx).

    Pour les sources clés (Gravatar, LastPass) : un échec passager faisait perdre les relances de pseudos.
    """
    for attempt in range(2):
        try:
            r = await client.get(url, timeout=timeout, **kwargs)
        except (httpx.TimeoutException, httpx.ConnectError):
            if attempt:
                raise
            continue
        if r.status_code < 500 or attempt:
            return r
    raise AssertionError("inaccessible")

"""Email : comptes créés avec cette adresse sur ~240 sites (bibliothèque user-scanner, remplace holehe).

- Modules « bruyants » (qui envoient un email de réinitialisation / vérification à la cible) : jamais lancés
  (allow_loud=False ; user-scanner tient la liste).
- Un « inscrit » de user-scanner reste à confirmer par une autre source (projet récent, faux positifs
  corrigés au fil des versions) : confidence = « à confirmer ».
- On utilise les briques internes de user-scanner (version figée dans requirements.txt) : sa fonction de
  scan complet est faite pour un terminal (barre de progression, impressions).
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from time import monotonic
from urllib.parse import urlsplit

import httpx

# user-scanner remplace le constructeur des clients httpx à l'import (proxy / délai global) ;
# sans proxy ni délai configuré c'est sans effet, mais on rétablit l'original pour le reste de l'application
_ORIG_ASYNC_INIT, _ORIG_INIT = httpx.AsyncClient.__init__, httpx.Client.__init__
from user_scanner.core import email_orchestrator as _eo  # noqa: E402
from user_scanner.core.helpers import ScanConfig, load_categories, load_modules  # noqa: E402
from user_scanner.core.result import Status  # noqa: E402

httpx.AsyncClient.__init__, httpx.Client.__init__ = _ORIG_ASYNC_INIT, _ORIG_INIT

from app.core.http import install_shared_ssl_context  # noqa: E402

install_shared_ssl_context()  # chaque module user-scanner crée son client : sans ça, ~37 s de boucle bloquée

from app.core.models import InputType, Query, Result  # noqa: E402
from app.core.registry import module  # noqa: E402
from app.core.request_limits import observed_urls  # noqa: E402
from app.core.tasks import run_bounded  # noqa: E402

CONFIG = ScanConfig(allow_loud=False)
MODULES = [(cat.capitalize(), m) for cat, path in load_categories(is_email=True).items() for m in load_modules(path)]
CONCURRENCY = 40
DEADLINE = 45  # secondes ; les sites non terminés passent en « inconnu »


# lien vers une boutique d'applications : ne désigne pas la plateforme elle-même
# (Babbel -> play.google.com était confondu avec le compte Google de GHunt)
STORE_HOSTS = {"play.google.com", "apps.apple.com", "itunes.apple.com", "chrome.google.com",
               "chromewebstore.google.com", "microsoft.com", "apps.microsoft.com"}


def _host(url: str | None) -> str | None:
    host = (urlsplit(url).hostname or "").removeprefix("www.") if url else ""
    return None if not host or host in STORE_HOSTS else host


def convert(r) -> Result | None:
    if r.status is Status.SKIPPED:
        return None
    url = r.url or None
    base = dict(module="user_scanner", platform=r.site_name or "?", url=url, domain=_host(url))
    data: dict = {"category": r.category}
    data.update({k: v for k, v in (r.extra or {}).items()})
    if r.media:
        data["media"] = dict(r.media)
    if r.status is Status.TAKEN:
        data["confidence"] = "à confirmer"
        return Result(**base, exists=True, availability="taken", data=data)
    if r.status is Status.AVAILABLE:
        return Result(**base, exists=False, availability="available", data=data)
    reason = r.reason
    if isinstance(reason, BaseException):  # ex. ReadTimeout('') : le message seul serait vide
        reason = f"{type(reason).__name__}: {reason}".rstrip(": ")
    return Result(**base, exists=None, availability="unknown", data=data, error=str(reason or "").strip()[:200] or "erreur sans détail")


@module(name="user_scanner", inputs={InputType.EMAIL}, timeout=DEADLINE + 10,
        description=f"Comptes créés avec l'email sur {len(MODULES)} sites (user-scanner, modules bruyants exclus)")
async def run(query: Query, client: httpx.AsyncClient) -> list[Result]:
    sem = asyncio.Semaphore(CONCURRENCY)
    async def one(cat, mod):
        urls: list[str] = []
        token = observed_urls.set(urls)
        start = monotonic()
        try:
            raw = await _eo._async_worker(mod, query.value, sem, CONFIG, cat_override=cat)
            if result := convert(raw):
                result.evidence_url = urls[-1] if urls else None
                result.collected_at = datetime.now(timezone.utc)
                result.latency = monotonic() - start
            return result
        finally:
            observed_urls.reset(token)

    outcomes = await run_bounded(
        {i: one(cat, m) for i, (cat, m) in enumerate(MODULES)}, DEADLINE)
    results = []
    for o in outcomes:
        if not o.timed_out and o.error is None:
            if o.value is not None:
                results.append(o.value)
            continue
        name = getattr(MODULES[o.key][1], "__name__", "?")
        # exception d'un sous-module : une carte « inconnu » avec sa cause, au lieu de disparaître
        error = "temps dépassé" if o.timed_out else f"{type(o.error).__name__}: {o.error}"[:200]
        results.append(Result(module="user_scanner", platform=name, exists=None, availability="unknown", error=error))
    return results

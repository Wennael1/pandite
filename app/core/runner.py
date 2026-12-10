"""Exécution parallèle des modules avec timeout individuel."""
from __future__ import annotations

import asyncio
import ipaddress
import logging
import time
from datetime import datetime, timezone
from typing import AsyncIterator

import httpx

from app.core import audit
from app.core.exclusions import excluded_site
from app.core.id_dates import discord_created_at, explicit_created_at, github_created_at, x_created_at
from app.core.models import InputType, Query, Result
from app.core.observations import observation_key
from app.core.registry import ModuleSpec
from app.core.request_limits import install_request_limits, observed_urls
from app.core.status import annotate
from app.core.tasks import cancel_and_wait, run_bounded

log = logging.getLogger(__name__)


def _source_url(value: str | None) -> str | None:
    if isinstance(value, str) and value:
        try:
            url = httpx.URL(value)
            if url.scheme in ("https", "http") and url.host and not url.userinfo:
                sensitive = ("token", "authorization", "password", "secret", "api_key", "apikey", "csrf")
                for key in url.params:
                    if any(word in key.lower() for word in sensitive):
                        url = url.copy_remove_param(key)
                return str(url)
        except (httpx.InvalidURL, ValueError):
            pass
    return None


async def _add_creation_dates(results: list[Result], client: httpx.AsyncClient) -> None:
    github: dict[str, list[Result]] = {}
    for r in results:
        if not r.exists or r.category != "account" or r.created_at:
            continue
        if r.module == "pgp_keys" and r.domain == "keys.openpgp.org":  # date de la clé, pas du compte
            continue
        r.created_at = explicit_created_at(r.data)
        if r.created_at:
            continue
        host = (r.domain or httpx.URL(_source_url(r.url) or "").host).lower().removeprefix("www.")
        decoder = {"x.com": x_created_at, "twitter.com": x_created_at, "discord.com": discord_created_at,
                   "discordapp.com": discord_created_at}.get(host)
        if decoder:
            field = "discord_id" if host.startswith("discord") else "twitter_id"
            value = r.data.get(field) or r.data.get("user_id") or r.data.get("id")
            if created := decoder(value):
                r.created_at = created.date().isoformat()
        elif host == "github.com" and client is not None:
            value = r.data.get("github_id") or r.data.get("user_id") or r.data.get("id")
            if type(value) in (str, int):
                github.setdefault(str(value), []).append(r)

    async def github_date(value: str, accounts: list[Result]):
        if created := await github_created_at(value, client):
            for r in accounts:
                r.created_at = created.date().isoformat()

    if github:
        await run_bounded({key: github_date(key, accounts) for key, accounts in github.items()}, deadline=5)


async def run_module(spec: ModuleSpec, query: Query, client: httpx.AsyncClient) -> list[Result]:
    if query.type is InputType.IP:
        address = ipaddress.ip_address(query.value)
        if not address.is_global or address.is_multicast or address.is_reserved:
            results = [Result(module=spec.name, platform=spec.name, exists=None, category="info",
                              status_detail="not_applicable", data={"motif": "Adresse IP à usage spécial."})]
            if (journal := audit.search_log.get()) is not None:
                journal.append(audit.entry_for(spec.name, "", query, audit.utc_now(),
                                               0, results, {"requests": [], "cache": []}, None))
            return results

    install_request_limits()
    urls: list[str] = []
    token = observed_urls.set(urls)
    run: dict = {"requests": [], "requests_total": 0, "cache": []}
    audit_token = audit.current_run.set(run)
    started_at, t0 = audit.utc_now(), time.monotonic()
    failure = None
    try:
        results = await asyncio.wait_for(spec.func(query, client), spec.timeout)
    except asyncio.TimeoutError:
        failure = f"timeout ({spec.timeout:g}s)"
        results = [Result(module=spec.name, platform=spec.name, exists=None, error=failure)]
    except Exception as e:  # un module en échec ne doit pas faire tomber la recherche
        log.exception("échec du module %s", spec.name)
        failure = f"{type(e).__name__}: {e}"[:300]
        results = [Result(module=spec.name, platform=spec.name, exists=None, error=failure)]
    except asyncio.CancelledError:  # recherche annulée : l'exécution interrompue reste au journal
        if (journal := audit.search_log.get()) is not None:
            entry = audit.entry_for(spec.name, audit.module_version(spec.func), query, started_at,
                                    time.monotonic() - t0, [], run, "annulé")
            entry["status"] = "cancelled"
            journal.append(entry)
        raise
    finally:
        observed_urls.reset(token)
        audit.current_run.reset(audit_token)
    duration = time.monotonic() - t0

    results = [r for r in results if not excluded_site(r.module, r.platform)]
    collected_at = datetime.now(timezone.utc)
    for r in results:
        annotate(r, spec.name)
        r.collected_at = r.collected_at or collected_at
        observed = urls[-1] if len(results) == 1 and len(set(urls)) == 1 else None
        if r.category != "link":
            r.evidence_url = (_source_url(r.evidence_url) or _source_url(r.data.get("proof_url"))
                              or _source_url(observed) or _source_url(r.url))
    await _add_creation_dates(results, client)
    for r in results:  # clé stable : relecture de l'analyste, comparaison entre recherches
        r.data.setdefault("_key", observation_key(r))
    journal = audit.search_log.get()
    if journal is not None:
        journal.append(audit.entry_for(spec.name, audit.module_version(spec.func), query, started_at, duration,
                                       results, run, failure))
    return results


async def iter_modules(
    query: Query, specs: list[ModuleSpec], client: httpx.AsyncClient
) -> AsyncIterator[tuple[ModuleSpec, list[Result], float]]:
    """Rend (module, résultats, durée) au fur et à mesure que chaque module termine."""
    loop = asyncio.get_running_loop()

    async def timed(spec: ModuleSpec):
        t0 = loop.time()
        res = await run_module(spec, query, client)
        return spec, res, loop.time() - t0

    tasks = [asyncio.ensure_future(timed(s)) for s in specs]
    try:
        for fut in asyncio.as_completed(tasks):
            yield await fut
    finally:  # client déconnecté : on arrête les modules restants
        await cancel_and_wait(*tasks)


async def run_all(query: Query, specs: list[ModuleSpec], client: httpx.AsyncClient) -> list[Result]:
    tasks = [asyncio.create_task(run_module(s, query, client)) for s in specs]
    try:
        batches = await asyncio.gather(*tasks)
        return [r for batch in batches for r in batch]
    finally:
        await cancel_and_wait(*tasks)

"""Budget HTTP partagé par les recherches concurrentes du serveur."""
from __future__ import annotations

import asyncio
import time
from collections import Counter
from contextvars import ContextVar
from urllib.parse import urlsplit
from weakref import WeakKeyDictionary

import aiohttp
import httpx
from curl_cffi.requests import AsyncSession

from app.core.audit import complete_request, record_request
from app.core.domains import registrable_domain

GLOBAL_LIMIT = 40
DOMAIN_LIMIT = 6

observed_urls: ContextVar[list[str] | None] = ContextVar("observed_urls", default=None)


class RequestBudget:
    def __init__(self):
        self.global_slots = asyncio.Semaphore(GLOBAL_LIMIT)
        self.domain_slots: dict[str, asyncio.Semaphore] = {}
        self.users: Counter[str] = Counter()

    async def acquire(self, host: str):
        domain = registrable_domain(host.lower().rstrip(".")) or host.lower()
        slots = self.domain_slots.setdefault(domain, asyncio.Semaphore(DOMAIN_LIMIT))
        self.users[domain] += 1

        def forget():
            self.users[domain] -= 1
            if not self.users[domain]:
                del self.users[domain]
                del self.domain_slots[domain]

        try:
            await slots.acquire()
            try:
                await self.global_slots.acquire()
            except BaseException:
                slots.release()
                raise
        except BaseException:
            forget()
            raise

        def release():
            self.global_slots.release()
            slots.release()
            forget()

        return release


_budgets: WeakKeyDictionary = WeakKeyDictionary()


async def _acquire(host: str):
    loop = asyncio.get_running_loop()
    if loop not in _budgets:
        _budgets[loop] = RequestBudget()
    return await _budgets[loop].acquire(host)


def _observe(url: str) -> None:
    urls = observed_urls.get()
    if urls is not None:
        urls.append(url)


class _LimitedStream(httpx.AsyncByteStream):
    def __init__(self, stream, release):
        self.stream = stream
        self.release = release

    async def __aiter__(self):
        async for chunk in self.stream:
            yield chunk

    async def aclose(self):
        try:
            await self.stream.aclose()
        finally:
            if self.release is not None:
                self.release()
                self.release = None


_installed = False


def install_request_limits() -> None:
    """Inclut les clients créés par Maigret et user-scanner."""
    global _installed
    if _installed:
        return
    send = httpx.AsyncClient._send_single_request
    connect = aiohttp.BaseConnector.connect
    curl_async = AsyncSession.request

    async def send_httpx(client, request):
        release = await _acquire(request.extensions.get("sni_hostname") or request.url.host)
        entry, t0 = None, time.monotonic()
        try:
            _observe(str(request.url))
            entry = record_request(request.method, str(request.url))
            response = await send(client, request)
            location = response.headers.get("location") if response.is_redirect else None
            complete_request(entry, status=response.status_code, started=t0, ended=time.monotonic(),
                             location=str(request.url.join(location)) if location else None)
            if response.is_closed:
                release()
            else:
                response.stream = _LimitedStream(response.stream, release)
            return response
        except BaseException as exc:
            complete_request(entry, error=exc, started=t0, ended=time.monotonic())
            release()
            raise

    async def connect_aiohttp(connector, req, traces, timeout):
        release = await _acquire(req.url.host or "")
        try:
            _observe(str(req.url))
            record_request(req.method, str(req.url))  # statut inconnu à ce niveau (connexion)
            connection = await connect(connector, req, traces, timeout)
            connection.add_callback(release)
            return connection
        except BaseException:
            release()
            raise

    async def send_curl_async(session, method, url, params=None, **kwargs):
        release = await _acquire(urlsplit(url).hostname or "")
        entry, t0 = None, time.monotonic()
        try:
            full = str(httpx.URL(url, params=params)) if params else url
            _observe(full)
            entry = record_request(method, full)
            response = await curl_async(session, method, url, params=params, **kwargs)
            complete_request(entry, status=getattr(response, "status_code", None),
                             final_url=str(getattr(response, "url", "") or "") or None,
                             started=t0, ended=time.monotonic())
            return response
        except BaseException as exc:
            complete_request(entry, error=exc, started=t0, ended=time.monotonic())
            raise
        finally:
            release()

    httpx.AsyncClient._send_single_request = send_httpx
    aiohttp.BaseConnector.connect = connect_aiohttp
    AsyncSession.request = send_curl_async
    _installed = True

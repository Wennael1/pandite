"""Capture de preuve À LA DEMANDE : copie d'écran (PNG) et HTML d'une page publique, horodatés et hachés.

Lancée seulement par un clic du visiteur sur un résultat (jamais en masse ni planifiée). Chromium sans tête
(Playwright) ouvre la page ; chaque requête de la page est refusée si son hôte ne pointe pas vers une adresse
publique (pas de réseau local), les téléchargements sont refusés. On garde : URL demandée, URL finale, statut
HTTP, titre, heure UTC, version de Chromium, et le SHA-256 du PNG et du HTML pour en vérifier l'intégrité.
"""
from __future__ import annotations

import asyncio
import hashlib
import importlib.util
from urllib.parse import urljoin, urlsplit

from app.core.audit import utc_now
from app.core.public_http import is_public_host

TIMEOUT_MS = 30_000
SETTLE_MS = 1_500  # laisse le temps aux profils rendus en JavaScript de s'afficher
VIEWPORT = {"width": 1280, "height": 900}
MAX_HEIGHT = 12_000  # au-delà, la copie d'écran est coupée (pages à défilement infini)
MAX_PNG = 15_000_000
MAX_HTML = 5_000_000
MAX_REDIRECTS = 10
USER_AGENT_NOTE = "Chromium sans tête (Playwright), JavaScript actif, sans cookie ni compte"
_slots = asyncio.Semaphore(2)


class CaptureRefused(ValueError):
    """Adresse refusée (non publique, schéma inconnu)."""


class CaptureUnavailable(RuntimeError):
    """Playwright ou Chromium absent du serveur."""


MISSING = ("La capture de preuve demande Playwright et Chromium sur le serveur : "
           "« pip install playwright » puis « playwright install chromium ».")


def available() -> bool:
    return importlib.util.find_spec("playwright") is not None


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


async def check_url(url: str) -> str:
    """URL http(s) sans identifiants dont l'hôte est public, sinon CaptureRefused."""
    try:
        parts = urlsplit(url.strip())
    except ValueError as exc:
        raise CaptureRefused("adresse invalide") from exc
    if parts.scheme not in ("http", "https") or not parts.hostname or parts.username or parts.password:
        raise CaptureRefused("adresse invalide (http ou https attendu, sans identifiants)")
    if not await is_public_host(parts.hostname):
        raise CaptureRefused("adresse refusée : elle ne pointe pas vers un serveur public")
    return url.strip()


class HostGuard:
    """Décide pour chaque requête de la page : seuls http(s) vers un hôte public, data: et blob: passent."""

    def __init__(self):
        self.cache: dict[str, bool] = {}
        self.blocked: list[str] = []

    async def allowed(self, url: str) -> bool:
        parts = urlsplit(url)
        if parts.scheme in ("data", "blob", "about"):
            return True
        if parts.scheme not in ("http", "https") or not parts.hostname:
            return False
        host = parts.hostname.lower()
        if host not in self.cache:
            self.cache[host] = await is_public_host(host)
        if not self.cache[host] and host not in self.blocked:
            self.blocked.append(host)
        return self.cache[host]


async def guarded_route(route, guard: HostGuard) -> None:
    """Chromium suit les redirections sans repasser par le routage : on les suit nous-mêmes, une par une,
    en vérifiant chaque hôte ; la cible finale (déjà vérifiée) est ensuite donnée au navigateur."""
    url = route.request.url
    if not await guard.allowed(url):
        return await route.abort("blockedbyclient")
    if urlsplit(url).scheme not in ("http", "https"):
        return await route.continue_()
    current = url
    for _ in range(MAX_REDIRECTS + 1):
        response = await route.fetch(url=current, max_redirects=0, timeout=TIMEOUT_MS)
        location = response.headers.get("location")
        if not (300 <= response.status < 400 and location):
            break
        current = urljoin(current, location)
        if not await guard.allowed(current):
            return await route.abort("blockedbyclient")
    else:
        return await route.abort("failed")
    if current != url:
        return await route.fulfill(status=302, headers={"location": current})
    await route.fulfill(response=response)


async def _render(url: str) -> dict:
    """Ouvre la page dans Chromium et renvoie PNG, HTML et métadonnées (sans hachage)."""
    from playwright.async_api import Error as PlaywrightError, async_playwright

    guard = HostGuard()

    async def route(r):
        await guarded_route(r, guard)

    try:
        async with async_playwright() as p:
            try:
                browser = await p.chromium.launch()
            except PlaywrightError as exc:
                if "Executable doesn't exist" in str(exc) or "playwright install" in str(exc):
                    raise CaptureUnavailable(MISSING) from exc
                raise
            try:
                ctx = await browser.new_context(viewport=VIEWPORT, accept_downloads=False,
                                                service_workers="block", locale="fr-FR")
                page = await ctx.new_page()
                await page.route("**/*", route)
                await page.route_web_socket("**/*", lambda ws: None)  # WebSocket simulé : jamais relié au serveur
                response = await page.goto(url, wait_until="load", timeout=TIMEOUT_MS)
                await page.wait_for_timeout(SETTLE_MS)
                height = await page.evaluate("() => document.documentElement.scrollHeight")
                clip = None
                if isinstance(height, (int, float)) and height > MAX_HEIGHT:
                    clip = {"x": 0, "y": 0, "width": VIEWPORT["width"], "height": MAX_HEIGHT}
                png = await page.screenshot(full_page=True, clip=clip, type="png")
                html = (await page.content()).encode("utf-8")
                return {"final_url": page.url, "status": response.status if response else None,
                        "title": (await page.title())[:300], "png": png, "html": html,
                        "browser": f"Chromium {browser.version}", "truncated": clip is not None,
                        "blocked_hosts": guard.blocked[:20]}
            finally:
                await browser.close()
    except CaptureUnavailable:
        raise
    except ModuleNotFoundError as exc:
        raise CaptureUnavailable(MISSING) from exc


async def capture(url: str) -> dict:
    """Capture une page publique : {url, final_url, status, title, captured_at, png, html, *_sha256, …}."""
    if not available():
        raise CaptureUnavailable(MISSING)
    url = await check_url(url)
    async with _slots:
        captured_at = utc_now()
        page = await _render(url)
    if len(page["png"]) > MAX_PNG or len(page["html"]) > MAX_HTML:
        raise CaptureRefused("page trop lourde pour être gardée comme preuve")
    return {"url": url, "captured_at": captured_at, "method": USER_AGENT_NOTE, **page,
            "png_sha256": sha256(page["png"]), "html_sha256": sha256(page["html"])}

"""Rapport en PDF : le HTML fabriqué par le navigateur du visiteur, imprimé par Chromium (déjà installé pour Maps).

Le HTML vient du visiteur : la page est rendue hors ligne, JavaScript coupé, toute requête refusée,
pour que le serveur ne contacte jamais une adresse glissée dans le rapport (réseau local compris).
"""
from __future__ import annotations

import asyncio
import html
import importlib.util

MAX_HTML = 8_000_000  # logos intégrés compris ; un dossier ordinaire pèse quelques centaines de Ko
_slots = asyncio.Semaphore(2)  # un Chromium par rapport : deux à la fois au plus


def available() -> bool:
    return importlib.util.find_spec("playwright") is not None


def footer(title: str, classification: str) -> str:
    left = html.escape(" · ".join(x for x in ("PANDITE", title, classification) if x))
    return ('<div style="width:100%;font:8px system-ui,sans-serif;color:#71717a;padding:0 14mm;'
            'display:flex;justify-content:space-between">'
            f'<span>{left}</span><span><span class="pageNumber"></span> / <span class="totalPages"></span></span></div>')


async def html_to_pdf(doc: str, title: str = "", classification: str = "") -> bytes:
    from playwright.async_api import async_playwright

    async with _slots, async_playwright() as p:
        browser = await p.chromium.launch()
        try:
            ctx = await browser.new_context(java_script_enabled=False, offline=True)
            page = await ctx.new_page()
            await page.route("**/*", lambda route: route.abort())  # data: (logos intégrés) n'est pas concerné
            await page.set_content(doc, wait_until="load")
            return await page.pdf(
                format="A4", print_background=True, prefer_css_page_size=True,
                display_header_footer=True, header_template="<span></span>",
                footer_template=footer(title, classification),
            )
        finally:
            await browser.close()

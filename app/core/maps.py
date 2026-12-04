"""Avis Google Maps publics d'un compte Google (Gaia ID), lus dans un Chromium invisible (Playwright).

La partie Maps de GHunt est cassée (endpoint interne refusé par Google) ; la page publique
google.com/maps/contrib/<gaia>/reviews reste lisible dans un vrai navigateur. Décision du propriétaire
du 2026-11-30. Un seul navigateur à la fois ; échec -> None (le lien reste affiché).
Testé sur un compte de test : nom affiché, niveau Local Guide et avis lus.
"""
from __future__ import annotations

import asyncio
import re

_SEM = asyncio.Semaphore(1)
WHEN_RE = re.compile(r"^(il y a|a |an? |\d+ |years?|months?|weeks?)", re.I)
STOP_LINES = ("J'aime", "Partager", "Réponse du propriétaire", "Durée d'attente", "Réservation", "Like", "Share")


def available() -> bool:
    try:
        import playwright  # noqa: F401
        return True
    except ImportError:
        return False


def parse_review(label: str, stars: str | None, text: str) -> dict:
    """Bloc texte d'un avis -> lieu, adresse, étoiles, date, texte (icônes privées retirées)."""
    lines = [l.strip() for l in text.split("\n") if l.strip() and not ("" <= l.strip()[0] <= "")]
    out = {"place": label, "address": lines[1] if len(lines) > 1 else None,
           "stars": int(stars[0]) if stars and stars[0].isdigit() else None, "when": None, "text": None}
    for i, line in enumerate(lines[2:], start=2):
        if out["when"] is None and WHEN_RE.match(line):
            out["when"] = line
            body = []
            for nxt in lines[i + 1:]:
                if nxt.startswith(STOP_LINES):
                    break
                body.append(nxt)
            out["text"] = " ".join(body) or None
            break
    return out


async def read_reviews(gaia: str, timeout_ms: int = 30000) -> dict | None:
    if not available():
        return None
    from playwright.async_api import async_playwright

    async with _SEM:
        try:
            async with async_playwright() as p:
                browser = await p.chromium.launch()
                try:
                    ctx = await browser.new_context(locale="fr-FR")
                    # consentement RGPD déjà donné : sinon Google affiche « Avant d'accéder à Google »
                    await ctx.add_cookies([{"name": "SOCS", "value": "CAI", "domain": ".google.com", "path": "/"}])
                    page = await ctx.new_page()
                    await page.goto(f"https://www.google.com/maps/contrib/{gaia}/reviews?hl=fr",
                                    wait_until="domcontentloaded", timeout=timeout_ms)
                    try:
                        await page.wait_for_selector("[data-review-id]", timeout=12000)
                    except Exception:
                        pass  # aucun avis public : la page s'affiche quand même
                    for btn in await page.query_selector_all("div[data-review-id] button[aria-expanded='false']"):
                        try:
                            await btn.click(timeout=800)  # déplie les textes coupés (« Plus »)
                        except Exception:
                            pass
                    items = await page.eval_on_selector_all("div[data-review-id][aria-label]", """els => els.map(e => ({
                        label: e.getAttribute('aria-label'),
                        stars: (e.querySelector('[role=img][aria-label]') || {}).ariaLabel || null,
                        text: e.innerText.slice(0, 1500)}))""")
                    body = await page.inner_text("body")
                finally:
                    await browser.close()
        except Exception:
            return None
    lines = [l.replace("\xa0", " ").strip() for l in body.split("\n") if l.strip()]  # Google : espaces insécables
    guide = next((l for l in lines if l.startswith("Local Guide")), None)
    name = None
    if guide:
        idx = lines.index(guide)
        name = lines[idx - 1] if idx > 0 else None
    seen, reviews = set(), []
    for it in items:
        if it["label"] in seen:
            continue
        seen.add(it["label"])
        reviews.append(parse_review(it["label"], it["stars"], it["text"]))
    return {"display_name": name, "local_guide": guide, "reviews": reviews}

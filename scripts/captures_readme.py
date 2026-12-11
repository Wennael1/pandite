"""Recrée la galerie du README avec un Chromium Playwright déjà installé.

Depuis la racine du dépôt : python -m scripts.captures_readme
Le serveur de test écoute sur 127.0.0.1:3109 et utilise un répertoire temporaire.
"""
from __future__ import annotations

import argparse
import json
import os
import socket
import subprocess
import sys
import time
from contextlib import contextmanager
from datetime import datetime
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, build_opener

from PIL import Image, ImageDraw
from playwright.sync_api import Browser, Page, Route, expect, sync_playwright

from app.core.models import InputType, Pivot, Query, Result
from app.core.observations import observation_key

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "docs" / "captures"
HOST, PORT = "127.0.0.1", 3109
ORIGIN = f"http://{HOST}:{PORT}"
DESKTOP = {"width": 1366, "height": 900}
MOBILE = {"width": 390, "height": 844}
PASSWORD = "pandite-capture-fictive"
EMAIL, HANDLE = "camille@example.invalid", "camille_exemple"
COLLECTED = datetime.fromisoformat("2026-12-09T14:30:00+00:00")
ELAPSED = 0.84


@contextmanager
def test_server(directory: Path):
    # Échouer avant le lancement si un autre service occupe déjà le port.
    with socket.socket() as probe:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        probe.bind((HOST, PORT))
    env = {key: value for key, value in os.environ.items()
           if not key.startswith(("PANDITE_", "UVICORN_"))}
    env.update(PANDITE_DATA_DIR=str(directory), PANDITE_ALLOW_NO_PASSWORD="1",
               PANDITE_PASSWORD=PASSWORD)
    server = subprocess.Popen(
        [sys.executable, "-m", "app.server", "--host", HOST, "--port", str(PORT)],
        cwd=ROOT, env=env,
    )
    try:
        # Ignorer les éventuels proxys de l'environnement pour le serveur local.
        opener = build_opener(ProxyHandler({}))
        deadline = time.monotonic() + 15
        while True:
            if server.poll() is not None:
                raise RuntimeError(f"Le serveur de test a quitté avec le code {server.returncode}.")
            try:
                with opener.open(f"{ORIGIN}/api/connexion", timeout=1) as response:
                    if json.load(response)["has_password"]:
                        break
            except OSError:
                pass
            if time.monotonic() >= deadline:
                raise RuntimeError(f"Le serveur de test ne répond pas sur {ORIGIN}.")
            time.sleep(0.1)
        yield
    finally:
        if server.poll() is None:
            server.terminate()
            try:
                server.wait(timeout=5)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait()


def demo_stream() -> str:
    """Même contrat NDJSON que /api/search/stream, sans exécuter de module."""
    query = Query(raw=EMAIL, value=EMAIL, type=InputType.EMAIL)
    pivot = Pivot(type=InputType.USERNAME, value=HANDLE, source="Pseudo public sur Gravatar")
    results = [
        Result(module="github_email", platform="GitHub", exists=True, category="account",
               domain="github.com", url=f"https://github.com/{HANDLE}",
               data={"username": HANDLE, "_origin": "email"}),
        Result(module="gravatar", platform="Gravatar", exists=True, category="account",
               domain="gravatar.com", url=f"https://gravatar.com/{HANDLE}", pivots=[pivot],
               data={"username": HANDLE, "verified_by_gravatar": False, "_origin": "email"}),
        Result(module=f"twitch_ivr · {HANDLE}", platform="Twitch", exists=True, category="account",
               domain="twitch.tv", url=f"https://www.twitch.tv/{HANDLE}",
               via=f"pseudo {HANDLE} ({pivot.source})",
               data={"username": HANDLE, "_origin": "pivot"}),
    ]
    for index, result in enumerate(results, start=1):
        result.collected_at = COLLECTED
        result.evidence_url = result.url
        result.data.update(_id=f"demo-{index}", _key=observation_key(result))

    def module_event(result: Result, elapsed: float) -> dict:
        return {"type": "module", "module": result.module, "elapsed": elapsed,
                "results": [result.model_dump(mode="json")]}

    pivot_data = pivot.model_dump(mode="json")
    events = [
        {"type": "start", "query": query.model_dump(mode="json"),
         "modules": [result.module for result in results[:2]]},
        module_event(results[0], 0.26),
        module_event(results[1], 0.39),
        {"type": "pivots", "pivots": [pivot_data], "modules": [results[2].module]},
        module_event(results[2], 0.71),
        {"type": "confirm", "confirmations": {
            "demo-1": {"level": "confirmé", "reason": "Source directe pour l’email (commits publics)."},
            "demo-2": {"level": "probable", "reason": "Compte déclaré sur Gravatar, sans vérification."},
            "demo-3": {"level": "possible", "reason": "Une seule source pour ce pseudo."},
        }, "late_results": [], "incomplete": [], "proposed_pivots": [],
         "pivots": [{**pivot_data, "status": "ok",
                     "counts": {"found": 1, "notfound": 0, "unknown": 0, "total": 1}}]},
        {"type": "done", "elapsed": ELAPSED},
    ]
    return "".join(json.dumps(event, ensure_ascii=False) + "\n" for event in events)


def search_response(route: Route) -> None:
    if route.request.method != "POST" or route.request.post_data_json["query"] != EMAIL:
        raise RuntimeError("Requête inattendue vers le flux de démonstration.")
    route.fulfill(content_type="application/x-ndjson", body=demo_stream())


def isolated_route(route: Route) -> None:
    url = urlsplit(route.request.url)
    # Les favicons déclenchent des téléchargements côté serveur. Les recherches
    # non interceptées sont aussi bloquées pour que le serveur ne sonde aucun site.
    if f"{url.scheme}://{url.netloc}" != ORIGIN:
        route.abort()
    elif url.path.startswith(("/api/icon/", "/api/search")):
        route.fulfill(status=404)
    elif url.path == "/api/history":
        route.fulfill(json=[{
            "id": 1, "query": EMAIL, "type": "email", "started_at": COLLECTED.timestamp(),
            "duration": ELAPSED, "summary": {"confirmé": 1, "probable": 1, "possible": 1},
            "cancelled": False, "has_results": True,
        }])
    else:
        route.continue_()


def new_page(browser: Browser, viewport: dict[str, int]) -> Page:
    context = browser.new_context(viewport=viewport, device_scale_factor=1, locale="fr-FR",
                                  timezone_id="Europe/Paris", reduced_motion="reduce",
                                  service_workers="block")
    context.route("**/*", isolated_route)
    page = context.new_page()
    page.route(f"{ORIGIN}/api/search/stream", search_response)
    return page


def accept_terms(page: Page) -> None:
    page.locator("#terms-check").check()
    page.locator("#terms-accept").click()
    expect(page.locator("#terms-dialog")).to_be_hidden()


def save(page: Page, name: str) -> None:
    page.evaluate("document.fonts.ready")
    png = page.screenshot(animations="disabled", caret="hide", scale="css")
    with Image.open(BytesIO(png)) as image:
        rgb = image.convert("RGB")
        optimized = BytesIO()
        rgb.save(optimized, format="PNG", optimize=True)
        if len(optimized.getbuffer()) >= 300_000:
            # La palette ne sert que si elle permet un encodage sans perte.
            colors = rgb.getcolors(maxcolors=256)
            if colors is not None:
                palette = BytesIO()
                rgb.quantize(colors=len(colors), dither=Image.Dither.NONE).save(
                    palette, format="PNG", optimize=True)
                if len(palette.getbuffer()) < len(optimized.getbuffer()):
                    optimized = palette
    path = OUTPUT / f"{name}.png"
    path.write_bytes(optimized.getbuffer())
    print(f"{path.name:25} {path.stat().st_size / 1000:6.1f} Ko", flush=True)


def search(page: Page) -> None:
    page.locator("#q").fill(EMAIL)
    page.locator("#go").click()
    expect(page.locator("#export")).to_be_enabled()
    page.locator("#tab-all").click()
    expect(page.locator("#cards .card")).to_have_count(3)


def analyze_image(page: Page) -> None:
    # Motif synthétique sans visage ni métadonnées personnelles, transmis en mémoire.
    image = Image.new("RGB", (480, 320), "#172b45")
    draw = ImageDraw.Draw(image)
    draw.ellipse((320, 38, 386, 104), fill="#f3bd75")
    draw.polygon(((0, 280), (143, 101), (330, 320), (0, 320)), fill="#778ea8")
    draw.polygon(((111, 320), (315, 148), (480, 278), (480, 320)), fill="#afbeca")
    png = BytesIO()
    image.save(png, format="PNG")
    page.goto(f"{ORIGIN}/image")
    page.locator("#img-file").set_input_files({
        "name": "illustration-fictive.png", "mimeType": "image/png", "buffer": png.getvalue(),
    })
    page.locator("#img-go").click()
    expect(page.locator("#img-result")).to_be_visible()
    save(page, "image")


def desktop_screens(page: Page) -> None:
    page.goto(f"{ORIGIN}/connexion")
    expect(page.locator("#login-form")).to_be_visible()
    expect(page.locator("#login-title")).to_have_text("Connexion")
    save(page, "connexion")
    page.locator("#password").fill(PASSWORD)
    page.locator("#login-submit").click()
    accept_terms(page)
    save(page, "accueil")

    search(page)
    page.locator("#show-possible").check()
    page.locator("#graph-panel").evaluate(
        "el => window.scrollBy(0, el.getBoundingClientRect().top - 12)")
    save(page, "resultats")
    page.locator("#theme-btn").click()
    expect(page.locator("html")).to_have_attribute("data-theme", "light")
    save(page, "resultats-clair")
    page.locator("#theme-btn").click()

    page.get_by_role("button", name="Rapport — GitHub", exact=True).click()
    page.get_by_role("button", name="Rapport — Gravatar", exact=True).click()
    assert page.evaluate("dossierWrite")
    page.goto(f"{ORIGIN}/rapport")
    expect(page.locator("#report-rows > li")).to_have_count(2)
    page.locator("#rm-case").fill("Exercice de démonstration")
    expect(page.frame_locator("#report-frame").get_by_text(
        "Exercice de démonstration", exact=True).first).to_be_visible()
    save(page, "rapport")

    page.goto(f"{ORIGIN}/historique")
    expect(page.get_by_role("link", name=f"Rouvrir la recherche {EMAIL}", exact=False)).to_be_visible()
    save(page, "historique")

    page.goto(f"{ORIGIN}/dorks")
    page.locator('[name="target"]').fill(HANDLE)
    page.locator('[name="site"]').fill("example.com")
    page.get_by_role("button", name="Construire", exact=True).click()
    expect(page.locator("#dork-output")).to_be_visible()
    save(page, "dorks")

    analyze_image(page)

    page.goto(f"{ORIGIN}/personas")
    page.locator("#gen-go").click()
    page.locator("#gen-save").click()
    expect(page.locator("#persona-detail h2")).to_be_visible()
    expect(page.locator(".persona-site-groups details").first).to_be_visible()
    page.locator(".persona-site-groups summary").first.click()
    page.locator("#persona-detail").evaluate(
        "el => el.scrollIntoView({block: 'start', behavior: 'instant'})")
    expect(page.get_by_role("heading", name="Créer les comptes du persona")).to_be_in_viewport()
    save(page, "personas")

    page.goto(f"{ORIGIN}/comptes")
    expect(page.locator("#g-status")).not_to_have_text("…")
    if page.locator("#g-form").is_visible():
        expect(page.locator("#steps-firefox")).to_be_visible()
    else:
        expect(page.locator("#g-unavailable")).to_be_visible()
    save(page, "mes-comptes")

    for path, name, ready in [
        ("/modules", "modules", "#modules-groups .mod-card"),
        ("/outils", "outils", "#contenu .tool-row"),
        ("/mentions-legales", "mentions-legales", "#donnees"),
    ]:
        page.goto(ORIGIN + path)
        expect(page.locator(ready).first).to_be_visible()
        save(page, name)


def dossier_screen(page: Page) -> None:
    page.goto(f"{ORIGIN}/rapport")
    rows = [
        {"query": {"type": "email", "value": EMAIL},
         "level": "1 — Confirmée",
         "result": {"module": "github_email", "platform": "GitHub", "category": "account", "exists": True,
                    "url": f"https://github.com/{HANDLE}", "created_at": "2021-06-17",
                    "collected_at": COLLECTED.isoformat(), "data": {"username": HANDLE}}},
        {"query": {"type": "username", "value": HANDLE},
         "level": "2 — Probablement vraie",
         "result": {"module": "bluesky", "platform": "Bluesky", "category": "account", "exists": True,
                    "url": f"https://bsky.app/profile/{HANDLE}.example.invalid", "created_at": "2024-02-08",
                    "collected_at": COLLECTED.isoformat(), "data": {"username": HANDLE}}},
        {"query": {"type": "email", "value": EMAIL},
         "result": {"module": "xposedornot", "platform": "XposedOrNot", "category": "info", "exists": True,
                    "data": {"breaches": ["Forum fictif (2023)"]}}},
    ]
    page.locator("#dossier-file").set_input_files({
        "name": "dossier-fictif.json", "mimeType": "application/json",
        "buffer": json.dumps({"generated_at": COLLECTED.isoformat(), "meta": {}, "rows": rows}).encode(),
    })
    page.locator("#dossier-import").click()
    expect(page.locator("#timeline-events li")).to_have_count(5)
    expect(page.locator("#dossier-graph svg a")).to_have_count(2)
    viewport = page.viewport_size
    page.set_viewport_size({**viewport, "height": 1050})
    page.locator(".dossier-analysis").first.evaluate(
        "el => window.scrollBy(0, el.getBoundingClientRect().top - 106)")
    save(page, "chronologie")
    page.set_viewport_size(viewport)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rapport-seul", action="store_true", help="Régénère uniquement la capture Chronologie.")
    args = parser.parse_args()
    OUTPUT.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="pandite-captures-", dir=ROOT) as temp:
        # Confiner aussi les fichiers temporaires de Playwright et Chromium.
        os.environ["TMPDIR"] = temp
        with test_server(Path(temp) / "serveur"), sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            desktop = new_page(browser, DESKTOP)
            if args.rapport_seul:
                desktop.goto(f"{ORIGIN}/connexion")
                desktop.locator("#password").fill(PASSWORD)
                desktop.locator("#login-submit").click()
                accept_terms(desktop)
                dossier_screen(desktop)
                return
            desktop_screens(desktop)
            dossier_screen(desktop)

            mobile = new_page(browser, MOBILE)
            mobile.context.add_cookies(desktop.context.cookies())
            mobile.goto(ORIGIN)
            expect(mobile.locator("#go")).to_be_visible()
            save(mobile, "accueil-mobile")
            search(mobile)
            mobile.locator("#results").evaluate(
                "el => el.scrollIntoView({block: 'start', behavior: 'instant'})")
            save(mobile, "resultats-mobile")
            browser.close()


if __name__ == "__main__":
    main()

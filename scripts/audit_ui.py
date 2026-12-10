"""Audit d'accessibilité (axe-core) de tous les écrans de PANDITE, serveur lancé.

    .venv/bin/python -m scripts.audit_ui [--url http://localhost:3100] [--mobile] [--json]

Dépendance de développement : requirements-dev.txt (axe-playwright-python).
Accepte les conditions d'utilisation (requêtes locales seulement), puis lance axe
sur chaque écran et affiche les violations par gravité. Code de sortie 1 s'il y en a.
"""
from __future__ import annotations

import argparse
import json
import sys

from axe_playwright_python.sync_playwright import Axe
from playwright.sync_api import sync_playwright

PAGES = ["/", "/historique", "/rapport", "/modules", "/dorks", "/outils",
         "/personas", "/image", "/comptes", "/mentions-legales"]
ORDER = {"critical": 0, "serious": 1, "moderate": 2, "minor": 3}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://localhost:3100")
    ap.add_argument("--mobile", action="store_true", help="écran 390 x 844 au lieu de 1366 x 900")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    size = {"width": 390, "height": 844} if args.mobile else {"width": 1366, "height": 900}
    axe, report = Axe(), {}
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_context(viewport=size).new_page()
        page.goto(args.url + "/")
        if page.locator("#terms-check").count():
            page.check("#terms-check")
            page.click("#terms-accept")
            page.wait_for_timeout(800)
        for path in PAGES:
            page.goto(args.url + path)
            page.wait_for_timeout(1200)
            if path == "/rapport":
                # L'origine du cadre sandboxé est opaque. Auditer les deux documents sans postMessage.
                options = {"resultTypes": ["violations"], "iframes": False}
                violations = axe.run(page, options=options).response["violations"]
                # L'aperçu interdit les scripts. Scanner une copie HTML dans une page isolée.
                preview = browser.new_page(viewport=size)
                try:
                    preview.route("**/*", lambda route: route.abort())
                    preview.set_content(page.locator("#report-frame").get_attribute("srcdoc") or "")
                    violations += axe.run(preview, options=options).response["violations"]
                finally:
                    preview.close()
            else:
                violations = axe.run(page).response["violations"]
            report[path] = sorted(
                ({"id": v["id"], "impact": v.get("impact") or "minor", "help": v["help"],
                  "nodes": [n["target"] for n in v["nodes"]][:5]} for v in violations),
                key=lambda v: ORDER.get(v["impact"], 9))
        browser.close()
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        for path, vs in report.items():
            print(f"{path:20} {'OK' if not vs else f'{len(vs)} violation(s)'}")
            for v in vs:
                print(f"    [{v['impact']}] {v['id']} : {v['help']} -> {v['nodes']}")
    return 1 if any(report.values()) else 0


if __name__ == "__main__":
    sys.exit(main())

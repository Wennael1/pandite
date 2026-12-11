"""Régressions de l'audit, sur données fictives et services simulés."""
import asyncio
import json
from types import SimpleNamespace
from urllib.parse import urlsplit

import httpx
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.core import store
from app.core.models import InputType, Result
from app.core.registry import ModuleSpec


@pytest.fixture
def client(tmp_path, monkeypatch):
    from app.main import app

    monkeypatch.setattr("app.core.sessions.DATA_DIR", tmp_path)
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "pandite.db")
    with TestClient(app) as client:
        assert client.post("/api/terms").is_success
        yield client


def test_persona_single_interest_and_malformed_keep(client):
    body = {"country": "FR", "keep": {"interests": ["poterie"], "usernames": ["alias_fictif"]}}
    response = client.post("/api/personas/generate", json=body)
    assert response.status_code == 200
    assert response.json()["interests"] == ["poterie"]
    assert "Poterie le week-end" in response.json()["bio"]
    for keep in ({"interests": "poterie"}, {"interests": [" "]}, {"first_name": ["Exemple"]}):
        assert client.post("/api/personas/generate", json={"keep": keep}).status_code == 422


def test_history_relaunch_comparison_and_limits(client, monkeypatch):
    monkeypatch.setattr("app.main.modules_for", lambda *_: [])
    request = {"query": "Camille Exemple, atelier", "type": "name", "mode": "advanced", "modules": ["locale"]}
    stream = client.post("/api/search/stream", json=request)
    first = json.loads(stream.text.splitlines()[-1])["history_id"]
    second = client.post("/api/search", json=request).json()["history_id"]
    ip = client.post("/api/search", json={"query": "192.0.2.10"}).json()["history_id"]
    assert client.get("/api/history").json()[1]["keyword"] == "atelier"
    rerun = client.get(f"/api/history/{first}/relaunch").json()
    assert {key: rerun[key] for key in request} == request
    route = "/api/history/compare"
    assert client.get(route, params={"old": first, "new": second}).is_success
    assert "même cible" in client.get(route, params={"old": first, "new": ip}).json()["detail"]
    assert "distinctes" in client.get(route, params={"old": first, "new": first}).json()["detail"]
    assert client.get("/api/history/2147483647/relaunch").status_code == 404
    for target in ("name", "company"):
        for path in ("/api/search", "/api/search/stream"):
            assert client.post(path, json={"query": "x" * 12000, "type": target}).status_code == 422
    assert client.put("/api/account/keys/github", json={"value": "x" * 12000}).status_code == 422


def test_reserved_ip_skips_sources_and_health(client, monkeypatch):
    async def external(*args):
        pytest.fail("Une source externe a été lancée sur une adresse réservée")

    def read_version(*args):
        pytest.fail("La version d’un module écarté ne doit pas être calculée")

    spec = ModuleSpec("source_fictive", frozenset({InputType.IP}), external)
    monkeypatch.setattr("app.main.modules_for", lambda *_: [spec])
    monkeypatch.setattr("app.core.audit.module_version", read_version)
    response = client.post("/api/search", json={"query": "192.0.2.10"}).json()
    assert response["results"][0]["status_detail"] == "not_applicable"
    assert response["results"][0]["error"] is None
    journal = client.get(f"/api/history/{response['history_id']}/journal").json()["journal"]
    assert journal[0]["status"] == "not_applicable" and not journal[0]["requests"]
    assert client.get("/api/health/sites").json()["sites"] == []


def test_key_verification_uses_github_quota_endpoint(client, monkeypatch):
    from app.main import app

    class GitHub:
        status = 200

        async def get(self, url, **kwargs):
            assert url == "https://api.github.com/rate_limit"
            assert kwargs["headers"]["Authorization"] == "Bearer cle_fictive"
            assert kwargs["follow_redirects"] is False
            return httpx.Response(self.status)

    service = GitHub()
    monkeypatch.setattr(app.state, "client", service)
    assert client.put("/api/account/keys/github", json={"value": "cle_fictive"}).is_success
    assert client.post("/api/account/keys/github/test").json() == {"verified": True}
    service.status = 401
    assert "refusé" in client.post("/api/account/keys/github/test").json()["detail"]
    service.status = 429
    assert client.post("/api/account/keys/github/test").status_code == 503


def test_dork_disconnect_cancels_pending_search(monkeypatch):
    from app.dork_routes import DorkRequest, build_or_search, dorks

    async def run():
        started = asyncio.Event()
        cancelled = asyncio.Event()

        async def search(*args):
            started.set()
            try:
                await asyncio.Future()
            finally:
                cancelled.set()

        async def receive():
            await started.wait()
            return {"type": "http.disconnect"}

        monkeypatch.setattr(dorks, "configured_url", lambda: "http://127.0.0.1:8888")
        monkeypatch.setattr(dorks, "search", search)
        request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(client=None)), receive=receive)
        with pytest.raises(HTTPException, match="499"):
            await asyncio.wait_for(build_or_search(DorkRequest(type="username", target="alias_fictif", search=True),
                                                   request), timeout=1)
        assert cancelled.is_set()

    asyncio.run(run())


def test_legal_data_inventory(client):
    text = client.get("/mentions-legales").text
    for word in ("relectures", "relevés", "empreintes", "Assistant IA", "serveur MCP", "personas"):
        assert word in text


@pytest.fixture
def browser(client):
    playwright = pytest.importorskip("playwright.sync_api")
    with playwright.sync_playwright() as driver:
        try:
            chrome = driver.chromium.launch()
        except playwright.Error as exc:
            if "Executable doesn't exist" not in str(exc):
                raise
            pytest.skip("Chromium Playwright indisponible")
        page = chrome.new_page()
        page.set_default_timeout(4000)

        def local(route):
            request = route.request
            url = urlsplit(request.url)
            if url.hostname != "testserver":
                route.abort()
                return
            response = client.request(request.method, url.path + ("?" + url.query if url.query else ""),
                                      content=request.post_data_buffer, headers=request.headers)
            headers = dict(response.headers)
            headers.pop("content-length", None)
            headers.pop("content-encoding", None)
            route.fulfill(status=response.status_code, headers=headers, body=response.content)

        page.route("**/*", local)
        yield page, playwright.expect
        chrome.close()


def test_browser_cancel_before_headers_and_filter_details(browser):
    page, expect = browser
    pending = []
    page.route("**/api/search/stream", lambda route: pending.append(route))
    page.goto("http://testserver/")
    page.locator("#q").fill("alias_fictif")
    page.locator("#go").click()
    expect(page.locator("#cancel-btn")).to_be_visible()
    expect(page.locator("#search-wait")).to_contain_text("Démarrage")
    page.locator("#cancel-btn").click()
    expect(page.locator("#search-wait")).to_have_text("Recherche annulée.")
    expect(page.locator("#go")).to_be_enabled()
    for route in pending:
        route.abort()
    page.unroute("**/api/search/stream")

    query = {"raw": "alias_fictif", "type": "username", "value": "alias_fictif"}
    result = {"module": "local", "platform": "Fiche", "exists": True, "category": "info",
              "data": {"nested": {"message": "marqueur-fictif-unique"}}}
    events = [{"type": "start", "query": query, "modules": ["local"]},
              {"type": "module", "module": "local", "elapsed": 0.1, "results": [result]},
              {"type": "done", "elapsed": 0.1}]
    page.route("**/api/search/stream", lambda route: route.fulfill(
        content_type="application/x-ndjson", body="\n".join(map(json.dumps, events))))
    page.locator("#go").click()
    page.locator("#filter").fill("marqueur-fictif-unique")
    card = page.get_by_role("tabpanel").get_by_text("Fiche", exact=True)
    expect(card).to_be_visible()
    page.locator("#filter").fill("sans correspondance")
    expect(card).to_be_hidden()


def test_browser_new_analysis_confirmation_and_server_failure(browser, client):
    page, expect = browser
    client.put("/api/dossier", json={"notes": "Note fictive"})
    page.add_init_script('localStorage.setItem("pandite-report-meta", \'{"case":"Cas fictif","client":"Client fictif"}\')')
    page.goto("http://testserver/")
    expect(page.locator("#q")).to_be_focused()
    page.once("dialog", lambda dialog: dialog.dismiss())
    page.locator("#new-analysis").click()
    assert client.get("/api/dossier").json()["notes"] == "Note fictive"
    page.route("**/api/dossiers/*/content", lambda route: route.fulfill(status=503))
    page.once("dialog", lambda dialog: dialog.accept())
    page.locator("#new-analysis").click()
    expect(page.locator("#error")).to_contain_text("Effacement impossible")
    path = "/api/dossiers/" + client.get("/api/dossiers").json()["active_id"]
    assert client.get(path).json()["meta"]["case"] == "Cas fictif"
    assert page.evaluate('localStorage.getItem("pandite-report-meta")') is None
    page.unroute("**/api/dossiers/*/content")
    page.once("dialog", lambda dialog: dialog.accept())
    page.locator("#new-analysis").click()
    expect(page.locator("#new-analysis")).to_be_enabled()
    assert page.evaluate('localStorage.getItem("pandite-report-meta")') is None
    assert client.get("/api/dossier").json()["notes"] == ""


def test_browser_relaunch_uses_opaque_link_and_waits(browser, client, monkeypatch):
    page, expect = browser
    monkeypatch.setattr("app.main.modules_for", lambda *_: [])
    client.post("/api/search", json={"query": "Camille Exemple, atelier", "type": "name", "mode": "advanced"})
    page.goto("http://testserver/historique")
    expect(page.get_by_role("link", name="Rouvrir la recherche Camille Exemple", exact=False)).to_be_visible()
    assert page.get_by_role("link", name="Relancer la recherche Camille Exemple").get_attribute("href").startswith("/#relance=")
    page.route("**/api/search/stream", lambda route: pytest.fail("Relance sans clic d’analyse"))
    page.get_by_role("link", name="Relancer la recherche Camille Exemple").click()
    expect(page.locator("#q")).to_have_value("Camille Exemple, atelier")
    expect(page.locator("#input-type")).to_have_value("name")
    expect(page.locator("#mode input[value=advanced]")).to_be_checked()
    assert "Camille" not in page.url


def test_browser_health_retry_and_dork_cancel(browser):
    page, expect = browser
    page.route("**/api/health/sites", lambda route: route.fulfill(status=503))
    page.goto("http://testserver/modules")
    expect(page.get_by_text("Mesures de santé indisponibles.")).to_be_visible()
    assert page.get_by_text("Aucune mesure sur 7 jours").count() == 0
    page.unroute("**/api/health/sites")
    page.locator("#health-retry").click()
    expect(page.get_by_text("Aucune mesure sur 7 jours").first).to_be_visible()

    page.route("**/api/dorks", lambda route: route.fulfill(json={
        "templates": {"username": []}, "filetypes": [], "searxng": True,
    }) if route.request.method == "GET" else None)
    page.goto("http://testserver/dorks")
    page.locator("[name=target]").fill("alias_fictif")
    page.locator("#dork-searxng").click()
    expect(page.locator("#dork-progress")).to_contain_text("en cours")
    expect(page.get_by_role("button", name="Construire")).to_be_enabled()
    page.locator("#dork-cancel").click()
    expect(page.locator("#dork-progress")).to_contain_text("annulée")
    expect(page.locator("#dork-searxng")).to_be_enabled()


def test_browser_image_error_clears_previous_result(browser):
    page, expect = browser
    page.goto("http://testserver/image")
    page.locator("#img-go").click()
    expect(page.locator("#img-error")).to_contain_text("Choisissez")
    page.locator("#img-result").evaluate("(node) => { node.hidden = false; }")
    page.locator("#img-file").set_input_files({"name": "fictif.png", "mimeType": "image/png", "buffer": b"illisible"})
    page.locator("#img-go").click()
    expect(page.locator("#img-error")).to_contain_text("Impossible de lire l’image")
    expect(page.locator("#img-result")).to_be_hidden()


def test_browser_persona_regeneration_error_and_journal(browser, client):
    page, expect = browser
    profile = client.post("/api/personas/generate", json={}).json()
    persona = client.post("/api/personas", json={"profile": profile}).json()
    page.goto("http://testserver/personas")
    page.locator("#gen-go").click()
    expect(page.locator("#gen-fields [name=first_name]")).to_be_visible()
    page.locator("#gen-fields [name=interests]").fill("poterie")
    regenerate = page.locator("#gen-fields").get_by_role("button", name="Régénérer Prénom")
    regenerate.click()
    expect(page.locator("#gen-fields [name=interests]")).to_have_value("poterie")
    expect(regenerate).to_be_focused()

    page.route("**/api/personas/generate", lambda route: route.fulfill(status=503, json={"detail": "Service fictif indisponible."}))
    regenerate.click()
    expect(page.locator("#gen-fields [role=alert]")).to_contain_text("Régénération impossible")

    page.get_by_text(f"{profile['first_name']} {profile['last_name']}", exact=True).click()
    page.get_by_text("Journal (1)", exact=True).click()
    field = page.get_by_role("textbox", name="Action effectuée")
    field.fill("Entrée de journal fictive")
    field.press("Enter")
    expect(page.get_by_text("Entrée de journal fictive", exact=False)).to_be_visible()
    expect(field).to_be_focused()
    assert len(client.get(f"/api/personas/{persona['id']}").json()["journal"]) == 2


def test_browser_accounts_labels_and_ia_link(browser, client):
    page, expect = browser
    client.put("/api/account/keys/github", json={"value": "cle_fictive"})
    client.put("/api/account/keys/otx", json={"value": "cle_fictive"})
    page.route("**/api/account/keys/github/test", lambda route: route.fulfill(json={"verified": True}))
    page.goto("http://testserver/comptes")
    expect(page.locator("#github .k-status")).to_contain_text("vérification non confirmée")
    expect(page.locator("#otx .k-test")).to_be_hidden()
    page.locator("#github .k-test").click()
    expect(page.locator("#github .k-status")).to_contain_text("vérifiée auprès de GitHub")
    page.goto("http://testserver/")
    page.evaluate("""() => panditeAI.run(document.querySelector("#ai-investigate"),
        document.querySelector("#ai-investigation-status"), "enquete", [])""")
    link = page.locator("#ai-investigation-status a")
    expect(link).to_have_attribute("href", "/comptes#assistant-ia")


def test_browser_reopens_server_results_and_switches_dossiers(browser, client, monkeypatch):
    page, expect = browser

    async def fictional(*args):
        return [Result(module="locale", platform="Fiche fictive", category="info", exists=True)]

    monkeypatch.setattr("app.main.modules_for", lambda *_: [ModuleSpec("locale", {InputType.USERNAME}, fictional)])
    client.post("/api/search", json={"query": "alias_fictif", "type": "username"})
    page.goto("http://testserver/historique")
    page.get_by_role("link", name="Rouvrir la recherche alias_fictif", exact=False).click()
    expect(page.get_by_text("Fiche fictive", exact=True)).to_be_visible()
    page.goto("http://testserver/rapport")
    expect(page.locator("#dossier-status")).to_have_text("Dossier actif.")
    page.locator("#dossier-name").fill("Dossier temporaire")
    page.locator("#dossier-create").click()
    expect(page.locator("#dossier-status")).to_have_text("Dossier créé.")
    created = page.locator("#dossier-select").input_value()
    page.locator("#rm-notes").fill("Note fictive isolée")
    page.locator("#dossier-select").select_option(label="Dossier 1")
    expect(page.locator("#rm-notes")).to_have_value("")
    page.locator("#dossier-select").select_option(created)
    expect(page.locator("#rm-notes")).to_have_value("Note fictive isolée")
    page.locator("#dossier-file").set_input_files({
        "name": "fictif.json", "mimeType": "application/json",
        "buffer": json.dumps({"generated_at": "2026-01-02T03:04:05Z", "meta": {}, "rows": [{
            "result": {"module": "locale", "platform": "<img src=x onerror=alert(1)>", "exists": True},
        }]}).encode(),
    })
    page.locator("#dossier-import-target").select_option("current")
    page.locator("#dossier-import").click()
    expect(page.locator("#dossier-status")).to_have_text("Import terminé.")
    expect(page.locator("#report-rows strong")).to_have_text("<img src=x onerror=alert(1)>")
    expect(page.locator("#report-rows img")).to_have_count(0)
    expect(page.locator("#shell-report-count")).to_have_text("(1)")

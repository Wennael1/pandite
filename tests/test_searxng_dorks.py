"""Contrat de recherche SearXNG et parcours Dorks, sans réseau."""
import asyncio
from urllib.parse import parse_qs

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core import store
from app.core.inputs import parse_input
from app.core.models import InputType
from app.modules import searxng_dorks as dorks


@pytest.mark.parametrize(("kind", "target", "title", "snippet"), [
    (InputType.NAME, "Élodie D’Arcy", "", "Actualités : ELODIE <strong>D’Arcy</strong> &amp; ses projets"),
    (InputType.USERNAME, "neolune", "Page de NÉOLUNE", ""),
    (InputType.EMAIL, "neolune@example.com", "", "Contact public : NEOLUNE@example.com"),
    (InputType.DOMAIN, "exemple.test", "Projets sur EXEMPLE.TEST", ""),
])
def test_module_filters_json_and_bounds_requests(monkeypatch, kind, target, title, snippet):
    monkeypatch.setenv("PANDITE_SEARXNG_URL", "http://searxng:8080")
    requests = []

    def respond(request):
        requests.append(request)
        return httpx.Response(200, json={
            "query": "exemple",
            "results": [
                {"url": "https://example.org/public", "title": title, "content": snippet, "engines": ["bing"]},
                {"url": "https://example.org/public#profil", "title": title, "content": snippet},
                {"url": f"https://example.org/{httpx.QueryParams({'q': target})}",
                 "title": "Page sans mention", "content": "", "engines": ["bing"]},
                {"url": "https://example.org/homonyme", "title": f"prefixe{target}suffixe"},
                {"url": "data:text/html,test", "title": target},
                {"url": "https://example.org/malformed", "title": [target], "content": None},
            ],
            "answers": [],
            "suggestions": [],
            "unresponsive_engines": [],
        })

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            return await dorks.run(parse_input(target, kind), client)

    results = asyncio.run(run())
    assert len(requests) == dorks.MAX_REQUESTS == 3
    for request in requests:
        assert request.method == "POST"
        assert request.url == "http://searxng:8080/search"
        payload = parse_qs(request.content.decode())
        assert payload["format"] == ["json"]
        assert target in payload["q"][0]
    assert len(results) == 1
    assert results[0].url == "https://example.org/public"
    assert results[0].confirmation == "possible" and results[0].category == "info"


def test_module_disabled_without_url(monkeypatch):
    monkeypatch.setenv("PANDITE_SEARXNG_URL", " ")
    result, = asyncio.run(dorks.run(parse_input("neolune"), None))
    assert result.exists is None
    assert result.status_detail == "not_configured"
    assert "PANDITE_SEARXNG_URL" in result.error


@pytest.mark.parametrize("response", [
    httpx.Response(403),
    httpx.Response(200, json={"results": "pas une liste"}),
    httpx.Response(200, text="<html></html>"),
])
def test_module_reports_api_errors(monkeypatch, response):
    monkeypatch.setenv("PANDITE_SEARXNG_URL", "http://searxng:8080")

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _: response)) as client:
            return await dorks.run(parse_input("neolune"), client)

    result, = asyncio.run(run())
    assert result.exists is None and result.error


def test_dork_page_requires_terms_and_only_searches_on_request(tmp_path, monkeypatch):
    monkeypatch.setattr("app.core.sessions.DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "pandite.db")
    monkeypatch.delenv("PANDITE_SEARXNG_URL", raising=False)
    from app.main import app

    requests = []

    def respond(request):
        requests.append(request)
        return httpx.Response(200, json={"results": [
            {"url": "https://example.org/profil", "title": "Profil neolune"},
        ]})

    payload = {
        "type": "username", "target": "neolune", "template": 0,
        "site": "github.com", "title": "Profil public", "path": "users", "filetype": "pdf",
        "exclusions": "pagination, autre lune", "after": "2025-01-01", "before": "2025-12-31",
    }
    expected = ('"neolune" site:github.com intitle:"Profil public" inurl:users '
                'filetype:pdf -"pagination" -"autre lune" after:2025-01-01 before:2025-12-31')
    with TestClient(app) as client:
        upstream = httpx.AsyncClient(transport=httpx.MockTransport(respond))
        with client.portal.wrap_async_context_manager(upstream):
            monkeypatch.setattr(app.state, "client", upstream)
            page = client.get("/dorks")
            assert page.status_code == 200 and 'src="/static/auth.js"' in page.text
            assert client.post("/api/dorks", json={**payload, "search": True}).status_code == 403
            assert client.post("/api/terms").status_code == 200
            catalog = client.get("/api/dorks").json()
            assert not catalog["searxng"]
            assert "Mentions sur GitHub" in catalog["templates"]["domain"]
            assert "Profils LinkedIn" in catalog["templates"]["name"]
            assert client.post("/api/dorks", json=payload).json() == {"query": expected}
            assert client.post("/api/dorks", json={**payload, "search": True}).status_code == 503
            automatic = client.post("/api/search", json={"query": "neolune", "modules": [dorks.MODULE]})
            assert automatic.json()["results"][0]["status_detail"] == "not_configured"
            monkeypatch.setenv("PANDITE_SEARXNG_URL", "http://searxng:8080")
            assert client.get("/api/dorks").json()["searxng"]
            for extra in ({"filetype": "env"}, {"path": "admin"}, {"target": 'neolune" intext:password'},
                          {"title": "index of"}, {"site": "pastebin.com"}, {"before": "2024-01-01"}):
                assert client.post("/api/dorks", json={**payload, **extra, "search": True}).status_code == 422
            assert not requests
            response = client.post("/api/dorks", json={**payload, "search": True})
            assert response.status_code == 200
            assert response.json()["results"][0]["confirmation"] == "possible"
            assert len(requests) == 1 and parse_qs(requests[0].content.decode())["q"] == [expected]

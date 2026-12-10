"""Contrat de recherche SearXNG et parcours Dorks, sans réseau."""
import asyncio
import re
from urllib.parse import parse_qs

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core import store
from app.core.inputs import parse_input
from app.core.models import InputType
from app.modules import searxng_dorks as dorks


FR_PHONE = "+33 1 99 00 12 34"
FR_VARIANTS = {
    "0199001234", "01 99 00 12 34", "01.99.00.12.34", "01-99-00-12-34",
    "+33199001234", FR_PHONE, "0033199001234", "0033 1 99 00 12 34",
}
US_PHONE = "+1 202 555 0142"
US_VARIANTS = {
    "(202) 555-0142", "2025550142", "+12025550142", "+1 202-555-0142", "0012025550142", "001 202-555-0142",
}


@pytest.mark.parametrize(("target", "expected"), [(FR_PHONE, FR_VARIANTS), (US_PHONE, US_VARIANTS)])
def test_phone_templates_include_all_variants(target, expected):
    query = parse_input(target, InputType.PHONE)
    for _, template in dorks.TEMPLATES[InputType.PHONE]:
        expression = dorks.expression(query, template, exact=False)
        phrases = re.findall(r'"([^"]+)"', expression)
        assert len(phrases) == len(expected) and set(phrases) == expected
        assert "(" + " OR ".join(f'"{phrase}"' for phrase in phrases) + ")" in expression
        assert not dorks.SENSITIVE.search(dorks.normalize(expression))
        for domain in re.findall(r"site:([\w.-]+)", expression):
            assert dorks.public_site(domain) == domain


@pytest.mark.parametrize(("target", "mentions", "unrelated"), [
    (FR_PHONE, sorted(FR_VARIANTS) + [
        "+33 (0)1 99 00 12 34", "01&nbsp;99.00–12‑34", "(01) 99001234",
    ], ("01 99 00 12 35", "01990012345", "010199001234", "01.99.00.12.34.56")),
    (US_PHONE, sorted(US_VARIANTS) + [US_PHONE, "202.555.0142"], ("202-555-0143", "+44 20 7946 0142")),
])
def test_automatic_phone_search_filters_mentions(monkeypatch, target, mentions, unrelated):
    monkeypatch.setenv("PANDITE_SEARXNG_URL", "http://searxng:8080")
    query = parse_input(target)
    assert query.type is InputType.PHONE
    requests = []
    urls = [f"https://example.org/{index}" for index in range(len(mentions))]

    def respond(request):
        requests.append(parse_qs(request.content.decode())["q"][0])
        return httpx.Response(200, json={"results": [
            {"url": url, "content" if index % 2 else "title": f"Contact <b>{mention}</b>."}
            for index, (url, mention) in enumerate(zip(urls, mentions))
        ] + [
            {"url": f"https://example.org/unrelated/{index}", "title": mention}
            for index, mention in enumerate(unrelated)
        ]})

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            return await dorks.run(query, client)

    assert [result.url for result in asyncio.run(run())] == urls
    assert requests == [dorks.expression(query, "{phrase}")]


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
            {"url": "https://example.org/contact", "content": "Contact au 01.99.00.12.34"},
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
            assert '<option value="phone">Téléphone</option>' in page.text
            assert client.post("/api/dorks", json={**payload, "search": True}).status_code == 403
            assert client.post("/api/terms").status_code == 200
            catalog = client.get("/api/dorks").json()
            assert not catalog["searxng"]
            assert "Mentions sur GitHub" in catalog["templates"]["domain"]
            assert "Profils LinkedIn" in catalog["templates"]["name"]
            assert catalog["templates"]["phone"] == [
                "Mention exacte (toutes les écritures)", "Annuaires et pages pro",
                "Petites annonces", "Réseaux sociaux",
            ]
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

            phone = {"type": "phone", "target": "01-99-00-12-34", "template": 3, "exact": False}
            built = client.post("/api/dorks", json=phone)
            assert built.status_code == 200
            expression = built.json()["query"]
            assert set(re.findall(r'"([^"]+)"', expression)) == FR_VARIANTS
            assert "site:facebook.com" in expression and "site:linkedin.com" in expression
            for extra in ({"target": "123"}, {"target": f"fuite {FR_PHONE}"},
                          {"title": "mot de passe"}, {"exclusions": "fuite"},
                          {"site": "pastebin.com"}, {"template": 4}):
                assert client.post("/api/dorks", json={**phone, **extra, "search": True}).status_code == 422
            assert len(requests) == 1
            response = client.post("/api/dorks", json={**phone, "target": FR_PHONE, "search": True})
            assert response.status_code == 200 and response.json()["query"] == expression
            assert [result["url"] for result in response.json()["results"]] == ["https://example.org/contact"]
            assert len(requests) == 2 and parse_qs(requests[-1].content.decode())["q"] == [expression]

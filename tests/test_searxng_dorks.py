"""Contrat de recherche SearXNG, parcours Dorks et vérification live facultative."""
import asyncio
import re
from base64 import urlsafe_b64encode
from urllib.parse import parse_qs

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core import store
from app.core.inputs import parse_input
from app.core.models import InputType
from app.core.registry import modules_for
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
    expected = dorks.automatic_expressions(query)
    assert requests == [expected[0], *expected]


@pytest.fixture(autouse=True)
def no_delay(monkeypatch):
    monkeypatch.setenv("PANDITE_SEARXNG_DELAY", "0")


def run_search(query, handler):
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await dorks.run(query, client)

    return asyncio.run(run())


def test_automatic_name_expressions():
    query = parse_input("Camillé Exemple, Exemple SA Lyon")
    assert dorks.automatic_expressions(query) == [
        '"Camillé Exemple"', '"Exemple Camillé"', '"Camille Exemple"', '"Exemple Camille"',
        '"Camille Exemple" Exemple SA Lyon', '"Camille Exemple" club', '"Camille Exemple" résultats course',
        '"Camille Exemple" apprenti', '"Camille Exemple" alternance', '"Camille Exemple" filetype:pdf',
        '"Camille Exemple" site:linkedin.com', '"Camille Exemple" site:facebook.com',
        '"Camille Exemple" site:instagram.com',
    ]
    assert dorks.automatic_expressions(parse_input("Camille Exemple"))[:3] == [
        '"Camille Exemple"', '"Exemple Camille"', '"Camille Exemple" club',
    ]
    assert '"Exemple Camille Anne"' in dorks.automatic_expressions(parse_input("Camille Anne Exemple"))
    assert '"Camille D\'Exemple"' in dorks.automatic_expressions(parse_input("Camille D’Exemple"))
    assert dorks.automatic_expressions(parse_input("Camille", InputType.NAME))[:2] == [
        '"Camille"', '"Camille" club',
    ]


def test_dork_keeps_explicit_publication_date(monkeypatch):
    monkeypatch.setenv("PANDITE_SEARXNG_URL", "http://searxng:8080")
    query = parse_input("alias-fictif", InputType.USERNAME)
    shared = {"url": "https://example.invalid/billet", "title": "Alias-fictif (2022)"}
    rows = [shared, {**shared, "publishedDate": "2023-02"},
            {"url": "https://example.invalid/autre", "title": "Alias-fictif en 2025"}]
    results = run_search(query, lambda _: httpx.Response(200, json={"results": rows}))
    assert results[0].data["date_publication"] == "2023-02"
    assert "date_publication" not in results[1].data


@pytest.mark.parametrize(("kind", "target", "first"), [
    (InputType.NAME, "Camille Exemple", ['"Camille Exemple"', '"Exemple Camille"']),
    (InputType.EMAIL, "camille@example.invalid", ['"camille@example.invalid"', '"camille"']),
    (InputType.USERNAME, "camille-exemple", ['"camille-exemple"', '"camille-exemple" site:github.com']),
    (InputType.PHONE, FR_PHONE, [f'"{FR_PHONE}"', '"01 99 00 12 34"', '"0199001234"', '"+33199001234"']),
    (InputType.PHONE, US_PHONE, ['"+1 202-555-0142"', '"202 555-0142"', '"2025550142"', '"+12025550142"']),
    (InputType.DOMAIN, "exemple.test", ['"exemple.test"', 'site:exemple.test']),
])
def test_automatic_expressions_are_simple_and_prioritized(kind, target, first):
    expressions = dorks.automatic_expressions(parse_input(target, kind))
    assert expressions[:len(first)] == first
    assert len(set(expressions)) == len(expressions)
    assert all(not re.search(r"\bOR\b|[()]", expr) for expr in expressions)
    if kind is InputType.PHONE:
        assert expressions == first


@pytest.mark.parametrize("target", ["Camille Exemple, mots de passe", "Camille Exemple, site:example.invalid"])
def test_automatic_keyword_guard(monkeypatch, target):
    monkeypatch.setenv("PANDITE_SEARXNG_URL", "http://searxng:8080")
    result, = run_search(parse_input(target), lambda _: pytest.fail("Requête inattendue"))
    assert result.exists is None and result.error


@pytest.mark.parametrize(("kind", "target", "title", "snippet", "url_path", "discarded"), [
    (InputType.NAME, "Camillé Exemple", "EXEMPLE", "Projet de <b>Camillé</b> &amp; équipe", "public", "Camillé"),
    (InputType.NAME, "Camillé Exemple", "EXEMPLE", "", "club/camill%C3%A9", "Camillé D’Exemplerie"),
    (InputType.NAME, "Camille Exemple", "", "", "camille_exemple", "Camille"),
    (InputType.NAME, "Camille D’Exemple", "d'Exemple", "Camille", "public", "Camille Exemple"),
    (InputType.USERNAME, "camille-exemple", "Page de CAMILLE-EXEMPLE", "", "public", "camille-exemple-2"),
    (InputType.USERNAME, "camille-exemple", "", "", "camille%2Dexemple", "camillé-exemple"),
    (InputType.EMAIL, "camille@example.invalid", "", "", "camille%40example.invalid", "camille"),
    (InputType.EMAIL, "camille@example.invalid", "", "CAMILLE@example.invalid", "public", "camille@example.invalid.test"),
    (InputType.DOMAIN, "exemple.test", "Projets sur EXEMPLE.TEST", "", "public", "pas-exemple.test"),
])
def test_module_filters_json_and_paginates(monkeypatch, kind, target, title, snippet, url_path, discarded):
    monkeypatch.setenv("PANDITE_SEARXNG_URL", "http://searxng:8080")
    requests = []
    real = f"https://example.org/{url_path}"

    def respond(request):
        assert request.method == "POST"
        assert request.url == "http://searxng:8080/search"
        payload = parse_qs(request.content.decode())
        assert payload["format"] == ["json"]
        assert payload["categories"] == ["general"]
        if kind is InputType.NAME:
            assert payload["locale"] == payload["language"] == ["fr-FR"]
        else:
            assert payload["locale"] == ["en"]
            assert "language" not in payload
        requests.append((payload["q"][0], payload["pageno"][0]))
        if payload["pageno"] == ["1"]:
            return httpx.Response(200, json={"results": []})
        return httpx.Response(200, json={"results": [
            {"url": real, "title": title, "content": snippet},
            {"url": f"{real}#profil", "title": title, "content": snippet},
            {"url": "https://example.org/homonyme", "title": discarded},
            {"url": "https://example.org/homonyme", "title": f"prefixe{target}suffixe"},
            {"url": "data:text/html,test", "title": target},
            {"url": "https://example.org/malformed", "title": [target], "content": None},
            {"url": "https://pastebin.com/public", "title": target},
        ]})

    query = parse_input(target, kind)
    result, = run_search(query, respond)
    first, *others = dorks.automatic_expressions(query)
    assert requests == [(first, "1"), (first, "2"), *((expr, "1") for expr in others)]
    assert result.url == real
    assert result.data["requête"] == requests[1][0]
    assert result.confirmation == "possible" and result.category == "info"


def test_replaces_internal_links_without_following_them(monkeypatch):
    monkeypatch.setenv("PANDITE_SEARXNG_URL", "http://searxng:8080")
    bing_url = urlsafe_b64encode(b"https://example.org/classement").decode().rstrip("=")

    def respond(request):
        assert request.url.host == "searxng"
        return httpx.Response(200, json={"results": [
            {"url": "http:///go/v1/test", "original_url": "https://example.org/camille-exemple"},
            {"url": "http://searxng:8080/go/v1/test", "title": "Camille Exemple"},
            {"url": "https://www.bing.com/ck/a?test=1", "title": "Camille Exemple"},
            {"url": f"https://www.bing.com/ck/a?u=a1{bing_url}", "title": "Camille Exemple"},
            {"url": "https://www.google.com/url?q=https%3A%2F%2Fexample.org%2Fcamille-exemple",
             "title": "Camille Exemple"},
            {"url": "https://duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.org%2Fclub",
             "title": "Exemple Camille"},
            {"url": "https://example.org/go/v1/test", "target_url": "https://pastebin.com/camille-exemple"},
        ]})

    assert [r.url for r in run_search(parse_input("Camille Exemple"), respond)] == [
        "https://example.org/camille-exemple", "https://example.org/classement", "https://example.org/club",
    ]


@pytest.mark.parametrize(("other_engine", "expected"), [
    ({}, "blocked"),
    ({"brave": "Suspended: HTTP 403"}, "blocked"),
    ({"brave": "Network error"}, "blocked"),
    ({"brave": None}, None),
])
def test_engine_blocking(monkeypatch, other_engine, expected):
    monkeypatch.setenv("PANDITE_SEARXNG_URL", "http://searxng:8080")
    requests = []
    problems = {"duckduckgo": "Suspended: CAPTCHA", "google cse": "too many requests"}
    failures = {name: message for name, message in (problems | other_engine).items() if message}

    def respond(request):
        requests.append(request.url.path)
        if request.url.path == "/config":
            engines = problems | other_engine
            return httpx.Response(200, json={"engines": [
                {"name": name, "enabled": True, "categories": ["general"]} for name in engines
            ] + [{"name": "bing", "enabled": False, "categories": ["general"]}]})
        return httpx.Response(200, json={"results": [], "unresponsive_engines": list(failures.items())})

    results = run_search(parse_input("camille-exemple"), respond)
    if expected:
        result, = results
        assert result.exists is None and result.status_detail == expected
        assert result.data["moteurs_en_échec"] == failures
        assert requests == ["/search", "/config"]
    else:
        assert results == []
        assert requests.count("/search") == 5 and requests.count("/config") == 1


@pytest.mark.parametrize(("configured", "expected"), [("0.75", 0.75), ("invalid", 2), (None, 2)])
def test_pause_between_search_requests(monkeypatch, configured, expected):
    monkeypatch.setenv("PANDITE_SEARXNG_URL", "http://searxng:8080")
    if configured is None:
        monkeypatch.delenv("PANDITE_SEARXNG_DELAY")
    else:
        monkeypatch.setenv("PANDITE_SEARXNG_DELAY", configured)
    actions = []

    async def wait(seconds):
        actions.append(seconds)

    def respond(request):
        actions.append(parse_qs(request.content.decode())["pageno"][0])
        return httpx.Response(200, json={"results": []})

    monkeypatch.setattr(dorks.asyncio, "sleep", wait)
    assert run_search(parse_input("camille-exemple"), respond) == []
    assert actions == ["1", expected, "2", expected, "1", expected, "1", expected, "1"]


@pytest.mark.parametrize("delay", ["0", "30"])
def test_budget_preserves_collected_mentions(monkeypatch, delay):
    monkeypatch.setenv("PANDITE_SEARXNG_URL", "http://searxng:8080")
    monkeypatch.setenv("PANDITE_SEARXNG_DELAY", delay)
    spec, = modules_for(InputType.NAME, {dorks.MODULE})
    assert spec.timeout == 90
    monkeypatch.setattr(dorks, "MODULE_TIMEOUT", 1.02)
    pages = []

    async def respond(request):
        pages.append(parse_qs(request.content.decode())["pageno"][0])
        if pages[-1] == "2":
            await asyncio.Event().wait()
        return httpx.Response(200, json={"results": [
            {"url": "https://example.org/camille-exemple"},
        ]})

    mention, timeout = run_search(parse_input("Camille Exemple"), respond)
    assert pages == (["1", "2"] if delay == "0" else ["1"])
    assert mention.exists is True
    assert timeout.exists is None and timeout.status_detail == "timeout"


@pytest.mark.live
def test_live_public_name_mentions(monkeypatch):
    if not dorks.configured_url():
        pytest.skip("PANDITE_SEARXNG_URL absent")
    monkeypatch.setenv("PANDITE_SEARXNG_DELAY", "3")

    async def run():
        async with httpx.AsyncClient(trust_env=False) as client:
            return await dorks.run(parse_input("Linus Torvalds"), client)

    results = asyncio.run(run())
    mentions = sum(result.exists is True for result in results)
    assert mentions >= 3, (mentions, [result.error for result in results if result.error])


def test_module_disabled_without_url(monkeypatch):
    monkeypatch.setenv("PANDITE_SEARXNG_URL", " ")
    result, = asyncio.run(dorks.run(parse_input("camille-exemple"), None))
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
            return await dorks.run(parse_input("camille-exemple"), client)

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

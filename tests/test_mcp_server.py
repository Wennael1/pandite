"""Outils MCP sur une API fictive, sans requête réseau ni données réelles."""
import asyncio
import json

import httpx
import pytest

pytest.importorskip("mcp")

from mcp.server.fastmcp.exceptions import ToolError
from app.core.sessions import COOKIE
from app.mcp_server import MAX_RESPONSE_BYTES, Pandite, create_server


async def call(server, name, **args):
    content, = await server.call_tool(name, args)
    return json.loads(content.text)


def mock_client(handler):
    return httpx.AsyncClient(base_url="http://pandite.test", transport=httpx.MockTransport(handler))


def test_all_tools_require_explicit_agreement():
    def unexpected(request):
        pytest.fail(f"Requête sans accord : {request.method} {request.url.path}")

    async def run():
        async with mock_client(unexpected) as client:
            server = create_server(Pandite(client, None, False))
            for name, args in (
                ("detect_type", {"valeur": "exemple.invalid"}),
                ("build_dorks", {"valeur": "exemple.invalid", "type": "domain"}),
                ("search", {"valeur": "exemple.invalid"}),
                ("get_results", {"id": 1}),
                ("list_history", {}),
            ):
                with pytest.raises(ToolError, match="PANDITE_MCP_ACCEPT_TERMS=1"):
                    await server.call_tool(name, args)

    asyncio.run(run())


def test_authentication_and_agreement_reuse_cookies():
    posts = []

    def handler(request):
        path = request.url.path
        if request.method == "POST":
            posts.append(path)
        if path == "/api/connexion" and request.method == "GET":
            return httpx.Response(200, json={"enabled": True})
        if path == "/api/connexion":
            assert json.loads(request.content) == {"password": "secret-fictif", "remember": False}
            return httpx.Response(204, headers={"set-cookie": "auth=test; Path=/"})
        if "auth=test" not in request.headers.get("cookie", ""):
            return httpx.Response(401)
        if path == "/api/terms" and request.method == "GET":
            if "sid=test" not in request.headers["cookie"]:
                return httpx.Response(200, json={"accepted": False}, headers={"set-cookie": "sid=test; Path=/"})
            return httpx.Response(200, json={"accepted": "/api/terms" in posts})
        assert "sid=test" in request.headers["cookie"]
        if path == "/api/terms":
            return httpx.Response(200, json={"accepted": True})
        if path == "/api/detect":
            assert request.url.params["q"] == "exemple.invalid"
            return httpx.Response(200, json={"type": "domain", "value": "exemple.invalid", "keyword": None})
        assert path == "/api/dorks"
        assert json.loads(request.content) == {
            "target": "exemple.invalid", "type": "domain", "template": 0, "search": False,
        }
        return httpx.Response(200, json={"query": 'site:exemple.invalid "profil"'})

    async def run():
        async with mock_client(handler) as client:
            server = create_server(Pandite(client, "secret-fictif", True))
            detect, dorks = await asyncio.gather(
                call(server, "detect_type", valeur="exemple.invalid"),
                call(server, "build_dorks", valeur="exemple.invalid", type="domain", modèle=0),
            )
            assert detect["type"] == "domain"
            assert dorks["query"].startswith("site:exemple.invalid")
            assert posts == ["/api/connexion", "/api/terms", "/api/dorks"]

    asyncio.run(run())


def test_search_summary_history_and_utf8_limit():
    pivot = {"type": "username", "value": "pseudo_fictif", "source": "module-test"}
    rows = [{
        "exists": True, "module": "module-test", "platform": "é" * 250,
        "url": "https://exemple.invalid/" + "x" * 800, "pivots": [pivot],
        "data": {"_id": str(index), "secret_fictif": "ne doit pas être renvoyé"},
    } for index in range(60)]
    events = [
        {"type": "module", "results": [*rows, {"exists": None, "status_detail": "quota", "module": "quota-test"}]},
        {"type": "pivots", "pivots": [pivot]},
        {"type": "confirm", "late_results": [], "proposed_pivots": [pivot], "confirmations": {
            str(index): {"level": "confirmé" if index == 59 else "possible", "reason": "motif fictif"}
            for index in range(60)
        }},
        {"type": "done", "history_id": 41},
    ]

    def handler(request):
        match request.url.path:
            case "/api/terms":
                assert request.method == "GET"
                return httpx.Response(200, json={"accepted": True})
            case "/api/modules":
                return httpx.Response(200, json=[
                    {"name": name, "enabled": enabled, "inputs": ["username"]}
                    for name, enabled in (("wmn", True), ("wmn_all", False), ("module-test", True),
                                          ("web_fingerprint", False))
                ])
            case "/api/search/stream":
                assert json.loads(request.content) == {
                    "query": "pseudo_fictif", "type": "username", "modules": ["wmn_all", "module-test"],
                }
                return httpx.Response(200, text="\n".join(map(json.dumps, events)))
            case "/api/history/41/results":
                confirmations = events[2]["confirmations"]
                return httpx.Response(200, json={
                    "results": [{**row, "confirmation": confirmations[str(i)]["level"],
                                 "confirmation_reason": confirmations[str(i)]["reason"]}
                                for i, row in enumerate(rows)] + [events[0]["results"][-1]],
                    "pivots": [pivot], "proposed_pivots": [pivot],
                })
            case "/api/history":
                assert request.url.params["limit"] == "20"
                return httpx.Response(200, json=[{
                    "id": 41, "query": "pseudo_fictif", "type": "username", "started_at": 1,
                    "duration": 1, "summary": {"confirmé": 1}, "cancelled": False,
                }])
            case _:
                pytest.fail(f"Route inattendue : {request.url.path}")

    async def run():
        async with mock_client(handler) as client:
            server = create_server(Pandite(client, None, True))
            result = await call(server, "search", valeur="pseudo_fictif", type="username", mode="avancé")
            assert result["id"] == 41
            assert result["niveaux"] == {"confirmé": 1, "probable": 0, "possible": 59}
            assert result["résultats"][0]["niveau"] == "confirmé"
            assert result["résultats"][0]["sources"] == ["module-test"]
            assert result["résultats_limités_par_quota"] == 1
            assert result["pivots_proposés"] == [pivot]
            assert result["tronqué"]
            content, = await server.call_tool("get_results", {"id": 41})
            assert len(content.text.encode()) <= MAX_RESPONSE_BYTES
            assert "secret_fictif" not in content.text
            saved = json.loads(content.text)
            assert len(result["résultats"]) < len(saved["résultats"]) < 40
            assert saved["tronqué"]
            assert (await call(server, "list_history"))["historique"][0]["id"] == 41

    asyncio.run(run())


def test_summary_includes_bounded_information_and_history_fallback():
    rows = [
        {"module": "searxng_dorks", "platform": "Sport de Camille Exemple", "category": "info",
         "exists": True, "url": "https://exemple.invalid/course",
         "data": {"requête": '"Camille Exemple"', "extrait": "Résultats de course"}},
        {"module": "xposedornot", "platform": "Fuites de données (noms)", "category": "info",
         "exists": True, "data": {"breaches": ["Portail Exemple (2025)"] * 20,
                                 "exposed_categories": ["valeur-fictive-confidentielle"]}},
        {"module": "gravatar", "platform": "Gravatar", "category": "account", "exists": True,
         "data": {"display_name": "Camille Exemple", "md5": "empreinte-fictive"}},
        {"module": "gravatar", "platform": "Compte lié", "category": "account", "exists": True},
        {"module": "ghunt", "platform": "Google", "category": "account", "exists": None,
         "status_detail": "action_required", "error": "Connexion Google requise"},
        {"module": "name_wikidata", "platform": "Wikidata", "category": "info", "exists": None,
         "data": {"action": "login_required"}, "error": "Contact Wikimedia requis"},
        {"module": "name_links", "platform": "Moteur", "category": "link", "exists": None,
         "status_detail": "info"},
    ]

    def handler(request):
        if request.url.path == "/api/terms":
            return httpx.Response(200, json={"accepted": True})
        if request.url.path == "/api/history/41/results":
            if request.headers.get("cookie") != f"{COOKIE}=session-fictive":
                return httpx.Response(404)
            return httpx.Response(200, json={"results": rows})
        if request.url.path == "/api/history/40/results":
            return httpx.Response(404)
        assert request.url.path == "/api/search/stream"
        events = [{"type": "module", "results": rows}, {"type": "done", "history_id": 41}]
        return httpx.Response(200, text="\n".join(map(json.dumps, events)))

    async def run():
        async with mock_client(handler) as client:
            server = create_server(Pandite(client, None, True))
            summary = await call(server, "search", valeur="camille@example.invalid")
            assert summary["total"] == 2
            assert summary["tronqué"]
            info = {row["module"]: row for row in summary["informations"]}
            assert set(info) == {"xposedornot", "gravatar", "ghunt", "name_wikidata", "searxng_dorks"}
            assert info["xposedornot"]["fuites"] == ["Portail Exemple"] * 12
            assert "valeur-fictive-confidentielle" not in json.dumps(summary)
            assert info["gravatar"]["display_name"] == "Camille Exemple"
            assert "empreinte-fictive" not in json.dumps(summary)
            assert info["ghunt"]["statut"] == info["name_wikidata"]["statut"] == "action_required"
            assert info["searxng_dorks"]["requête"] == '"Camille Exemple"'
            client.cookies.set(COOKIE, "session-fictive")
            fresh_server = create_server(Pandite(client, None, True))
            assert (await call(fresh_server, "get_results", id=41))["informations"] == summary["informations"]
            with pytest.raises(ToolError, match="introuvables"):
                await server.call_tool("get_results", {"id": 40})
            client.cookies.set(COOKIE, "autre-session-fictive")
            with pytest.raises(ToolError, match="introuvables"):
                await server.call_tool("get_results", {"id": 41})

    asyncio.run(run())


@pytest.mark.parametrize(("scenario", "message"), [
    ("offline", "Impossible de joindre PANDITE"),
    ("password", "PANDITE exige un mot de passe"),
    ("wrong_password", "Mot de passe PANDITE incorrect"),
    ("quota", "Quota ou limite de requêtes"),
    ("interrupted", "Flux de recherche PANDITE interrompu"),
])
def test_errors(scenario, message):
    def handler(request):
        if scenario == "offline":
            raise httpx.ConnectError("panne fictive", request=request)
        if request.url.path == "/api/terms":
            if scenario in ("password", "wrong_password"):
                return httpx.Response(401)
            return httpx.Response(200, json={"accepted": True})
        if request.url.path == "/api/connexion":
            return httpx.Response(200, json={"enabled": True}) if request.method == "GET" else httpx.Response(401)
        assert request.url.path == "/api/search/stream"
        if scenario == "quota":
            return httpx.Response(429)
        return httpx.Response(200, text='{"type":"start"}\n')

    async def run():
        async with mock_client(handler) as client:
            server = create_server(Pandite(client, "invalide" if scenario == "wrong_password" else None, True))
            with pytest.raises(ToolError, match=message):
                await server.call_tool("search", {"valeur": "exemple.invalid"})

    asyncio.run(run())

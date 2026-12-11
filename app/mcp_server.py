"""Client MCP stdio de l'API PANDITE. Lancer avec python -m app.mcp_server."""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
from collections import Counter
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated, Literal

import httpx
from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from pydantic import Field

from app.core.models import InputType
from app.core.sessions import COOKIE

LEGAL = "Usage légal : soi-même, personne consentante, CTF."
TERMS_REQUIRED = (
    "Lisez les conditions de PANDITE sur /mentions-legales. Si vous les acceptez, "
    "définissez PANDITE_MCP_ACCEPT_TERMS=1 dans la configuration du client MCP et redémarrez-le."
)
MAX_RESPONSE_BYTES = 12_000
MAX_BREACH_NAMES = 12
LEVELS = ("confirmé", "probable", "possible")
Value = Annotated[str, Field(min_length=1, max_length=320)]
DorkType = Literal["username", "name", "email", "phone", "domain"]


def _json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _response(fields: dict, **lists: list) -> str:
    """Réponse JSON valide, avec coupure entre éléments et budget UTF-8 commun."""
    payload = {**fields, **{key: [] for key in lists}, "tronqué": fields.get("tronqué", False)}
    for key, items in lists.items():
        for item in items:
            payload[key].append(item)
            if len(_json(payload).encode("utf-8")) >= MAX_RESPONSE_BYTES:
                payload[key].pop()
                payload["tronqué"] = True
                break
    return _json(payload)


def _text(value: str | None, limit: int = 320) -> str | None:
    if value is not None and len(value) > limit:
        return value[:limit - 1] + "…"
    return value


def _pivot(pivot: dict) -> dict:
    return {"type": _text(pivot.get("type"), 16), "value": _text(pivot.get("value"), 160),
            "source": _text(pivot.get("source"), 100)}


def _result(row: dict, confirmation: dict) -> dict:
    level = confirmation.get("level", row.get("confirmation"))
    sources = [_text(row["module"])]
    if evidence_url := row.get("evidence_url"):
        sources.append(_text(evidence_url, 512))
    return {
        "niveau": level if level in LEVELS else None,
        "plateforme": _text(row["platform"]),
        "url": _text(row.get("url"), 512),
        "sources": sources,
        "motif": _text(confirmation.get("reason", row.get("confirmation_reason"))),
        "pivots": [_pivot(pivot) for pivot in row.get("pivots", [])[:2]],
    }


def _information(row: dict) -> tuple[int, dict] | None:
    module = row["module"].split(" ·", 1)[0]
    data = row.get("data") or {}
    action = row.get("status_detail") == "action_required" or data.get("action") == "login_required"
    gravatar = module == "gravatar" and row.get("platform") == "Gravatar"
    info = row.get("category") == "info"
    if not (action or info or (gravatar and row["exists"] is True)):
        return None
    item = {
        "module": _text(module, 80),
        "plateforme": _text(row.get("platform"), 160),
        "url": _text(row.get("url"), 512),
        "statut": "action_required" if action else row.get("status_detail") or (
            "trouvé" if row["exists"] else "non trouvé" if row["exists"] is False else "inconnu"),
    }
    if message := row.get("error"):
        item["message"] = _text(message, 240)
    if module == "xposedornot":
        names = data.get("breaches") or []
        item["fuites"] = [_text(re.sub(r" \((?:\d{4}|date \?)\)$", "", name), 100)
                          for name in names[:MAX_BREACH_NAMES]]
        if len(names) > MAX_BREACH_NAMES:
            item["tronqué"] = True
    if gravatar and row["exists"] is True:
        for key in ("display_name", "username"):
            if value := data.get(key):
                item[key] = _text(value, 160)
    if module == "searxng_dorks":
        for key in ("requête", "extrait"):
            if value := data.get(key):
                item[key] = _text(value, 400)
    priority = 0 if action or gravatar or module == "xposedornot" else 1 if module == "searxng_dorks" else 2
    return priority, item


def _check(response: httpx.Response) -> None:
    status = response.status_code
    if response.is_success:
        return
    if status == 401:
        if response.request.url.path.endswith("/api/connexion"):
            raise ToolError("Mot de passe PANDITE incorrect. Vérifiez PANDITE_PASSWORD.")
        raise ToolError("Connexion PANDITE requise. Vérifiez PANDITE_PASSWORD ou la protection de l’instance.")
    if status == 403:
        raise ToolError(TERMS_REQUIRED)
    if status == 429:
        if response.request.url.path.endswith("/api/connexion"):
            raise ToolError("Trop de tentatives de connexion PANDITE. Réessayez plus tard.")
        raise ToolError("Quota ou limite de requêtes PANDITE atteint. Réessayez plus tard.")
    if status == 422:
        detail = response.json().get("detail")
        if isinstance(detail, str):
            raise ToolError(f"Paramètres refusés par PANDITE. {_text(detail)}")
        raise ToolError("Paramètres refusés par PANDITE. Vérifiez la valeur, le type ou le modèle.")
    raise ToolError(f"L’API PANDITE a renvoyé une erreur HTTP {status}.")


class Pandite:
    def __init__(self, client: httpx.AsyncClient, password: str | None, accept_terms: bool):
        self.client = client
        self.password = password
        self.accept_terms = accept_terms
        self.session_lock = asyncio.Lock()

    async def request(self, method: str, path: str, **kwargs) -> httpx.Response:
        response = await self.client.request(method, path, **kwargs)
        _check(response)
        return response

    @asynccontextmanager
    async def session(self) -> AsyncIterator[str | None]:
        if not self.accept_terms:
            raise ToolError(TERMS_REQUIRED)
        try:
            async with self.session_lock:
                terms = await self.client.get("/api/terms")
                if terms.status_code == 401:
                    auth = (await self.request("GET", "/api/connexion")).json()
                    if not auth["enabled"]:
                        raise ToolError("Configurez d’abord la protection de PANDITE sur /connexion.")
                    if not self.password:
                        raise ToolError("PANDITE exige un mot de passe. Définissez PANDITE_PASSWORD dans le client MCP.")
                    await self.request("POST", "/api/connexion", json={"password": self.password, "remember": False})
                    terms = await self.client.get("/api/terms")
                _check(terms)
                if terms.json()["accepted"] is not True:
                    accepted = await self.request("POST", "/api/terms")
                    if accepted.json()["accepted"] is not True:
                        raise ToolError(TERMS_REQUIRED)
                sid = self.client.cookies.get(COOKIE)
            yield sid
        except (httpx.TimeoutException, TimeoutError) as exc:
            raise ToolError("Le délai de réponse de PANDITE est dépassé.") from exc
        except httpx.InvalidURL as exc:
            raise ToolError("PANDITE_URL est invalide.") from exc
        except httpx.RequestError as exc:
            raise ToolError("Impossible de joindre PANDITE. Vérifiez PANDITE_URL et que le serveur fonctionne.") from exc
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            raise ToolError("Réponse inattendue de l’API PANDITE.") from exc

    async def detect_type(self, valeur: Value) -> str:
        async with self.session():
            data = (await self.request("GET", "/api/detect", params={"q": valeur})).json()
            if data.get("error"):
                raise ToolError(_text(data["error"]))
            return _json({key: _text(data.get(key)) for key in ("type", "value", "keyword")})

    async def search(self, valeur: Value, type: InputType | None = None,
                     mode: Literal["simple", "avancé"] = "simple") -> str:
        async with self.session(), asyncio.timeout(600):
            modules = None
            if mode == "avancé":
                catalog = (await self.request("GET", "/api/modules")).json()
                modules = [m["name"] for m in catalog if m["name"] == "wmn_all" or (
                    m["enabled"] and m["name"] not in {"wmn", "web_fingerprint"} and m["inputs"] != ["image"]
                )]
                if not modules:
                    raise ToolError("Aucun module disponible en mode avancé.")
            body = {"query": valeur, "type": type, "modules": modules}
            fields, rows, information, launched, proposed = await self.search_summary(body)
            summaries = {"pivots_lancés": launched[:6], "pivots_proposés": proposed[:6]}
            truncated = len(launched) > 6 or len(proposed) > 6 or any(item.get("tronqué") for item in information)

            def render(account_limit: int, info_limit: int) -> str:
                return _response(
                    {**fields, "tronqué": truncated or len(rows) > account_limit or len(information) > info_limit},
                    **summaries, informations=information[:info_limit], résultats=rows[:account_limit],
                )

            return render(8, 8)

    async def search_summary(self, body: dict) -> tuple[dict, list, list, list, list]:
        rows, launched, proposed = [], [], []
        confirmations = {}
        quota_count = 0
        async with self.client.stream("POST", "/api/search/stream", json=body,
                                      timeout=httpx.Timeout(300, connect=5)) as stream:
            if not stream.is_success:
                await stream.aread()
                _check(stream)
            async for line in stream.aiter_lines():
                if not line.strip():
                    continue
                event = json.loads(line)
                match event["type"]:
                    case "module":
                        for row in event["results"]:
                            if row.get("status_detail") == "quota":
                                quota_count += 1
                            rows.append(row)
                    case "pivots":
                        # Cet événement contient la liste cumulée, même après plusieurs vagues.
                        launched = event["pivots"]
                    case "confirm":
                        confirmations = event["confirmations"]
                        rows.extend(event["late_results"])
                        proposed = event["proposed_pivots"]
                    case "done":
                        history_id = event.get("history_id")
                        if not isinstance(history_id, int) or history_id < 1:
                            raise ToolError("PANDITE n’a pas attribué d’identifiant à la recherche.")
                        break
            else:
                raise ToolError("Flux de recherche PANDITE interrompu avant la fin.")
        return self.summarize(history_id, rows, launched, proposed, confirmations, quota_count)

    @staticmethod
    def summarize(history_id, rows, launched, proposed, confirmations, quota_count):
        results = [_result(row, confirmations.get(row.get("data", {}).get("_id"), {})) for row in rows
                   if row["exists"] is True and row.get("category") in (None, "account")]
        info = [item for row in rows if (item := _information(row)) is not None]
        info.sort(key=lambda item: item[0])
        counts = Counter(row["niveau"] for row in results)
        order = {level: index for index, level in enumerate((*LEVELS, None))}
        results.sort(key=lambda row: order[row["niveau"]])
        fields = {
            "id": history_id, "total": len(results),
            "niveaux": {level: counts[level] for level in LEVELS},
            "résultats_limités_par_quota": quota_count,
        }
        return fields, results, [item for _, item in info], [_pivot(p) for p in launched], [_pivot(p) for p in proposed]

    async def get_results(self, id: Annotated[int, Field(ge=1)]) -> str:
        async with self.session():
            response = await self.client.get(f"/api/history/{id}/results")
            if response.status_code == 404:
                raise ToolError("Résultats introuvables dans l’historique de cette session.")
            _check(response)
            payload = response.json()
            rows = payload["results"]
            fields, accounts, info, launched, proposed = self.summarize(
                id, rows, payload.get("pivots", []), payload.get("proposed_pivots", []), {},
                sum(row.get("status_detail") == "quota" for row in rows))
            return _response(
                {**fields, "tronqué": any(item.get("tronqué") for item in info)},
                pivots_lancés=launched, pivots_proposés=proposed, informations=info, résultats=accounts,
            )

    async def list_history(self) -> str:
        async with self.session():
            items = (await self.request("GET", "/api/history", params={"limit": 20})).json()
            entries = [{
                "id": item["id"], "query": _text(item["query"]), "type": _text(item["type"]),
                "started_at": item["started_at"], "duration": item["duration"], "cancelled": item["cancelled"],
                "summary": {level: item["summary"][level] for level in LEVELS if level in item["summary"]},
            } for item in items]
            return _response({}, historique=entries)

    async def build_dorks(self, valeur: Value, type: DorkType,
                          modèle: Annotated[int, Field(ge=0)] | None = None) -> str:
        async with self.session():
            response = await self.request("POST", "/api/dorks", json={
                "target": valeur, "type": type, "template": modèle, "search": False,
            })
            return _json({"query": _text(response.json()["query"], 1_000)})


def create_server(pandite: Pandite) -> FastMCP:
    server = FastMCP("pandite")
    for tool, description in (
        (pandite.detect_type, "Détecte le type d’une valeur et renvoie sa forme normalisée."),
        (pandite.search, "Attend la fin d’une recherche PANDITE et renvoie son identifiant et un résumé. "
         "Le mode avancé étend la couverture des pseudos."),
        (pandite.get_results, "Relit par identifiant les résultats conservés dans l’historique de cette session."),
        (pandite.list_history, "Liste jusqu’à 20 recherches récentes dans l’historique de cette session."),
        (pandite.build_dorks, "Construit une requête de recherche publique sans l’exécuter. "
         "Le modèle est facultatif et son indice commence à zéro."),
    ):
        server.add_tool(tool, description=f"{description} {LEGAL}", structured_output=False)
    return server


async def main() -> None:
    # Les URL de détection contiennent les valeurs saisies. Évite de les recopier dans les logs MCP.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    async with httpx.AsyncClient(
        base_url=os.environ.get("PANDITE_URL", "http://127.0.0.1:8765"),
        timeout=10,
        trust_env=False,
    ) as client:
        pandite = Pandite(client, os.environ.get("PANDITE_PASSWORD"), os.environ.get("PANDITE_MCP_ACCEPT_TERMS") == "1")
        await create_server(pandite).run_stdio_async()


if __name__ == "__main__":
    asyncio.run(main())

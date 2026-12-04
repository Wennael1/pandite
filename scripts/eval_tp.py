"""Évaluation sur des cas de TP : ce que l'outil retrouve, rate, ou ajoute.

Les cas restent LOCAUX (data/tp_cases.json, ignoré par git, ou le chemin donné par PANDITE_TP_CASES) :
aucune donnée de persona ou de compte de test n'est versionnée.

Usage : .\\.venv\\Scripts\\python.exe -m scripts.eval_tp [id_du_cas ...]

- rappel : comptes attendus retrouvés (même plateforme + même pseudo, ou même URL) ;
- « en plus » : comptes trouvés non attendus. Pas forcément faux (la persona peut avoir d'autres
  comptes), mais un « confirmé » en plus mérite d'être vérifié à la main ;
- requêtes réelles : à lancer ponctuellement, pas dans la suite pytest.
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from app.core.inputs import parse_input
from app.core.investigation import base_domain, investigate
from app.core.models import InputType, Result
from app.core.registry import discover, modules_for

CASES = Path(os.environ.get("PANDITE_TP_CASES", Path(__file__).resolve().parent.parent / "data" / "tp_cases.json"))


def _norm(u: str | None) -> str:
    return (u or "").lower().lstrip("@").strip("/")


def _dom(url: str | None) -> str | None:
    return base_domain(urlsplit(url).hostname) if url else None


def matches(expected: dict, r: Result) -> bool:
    if not r.exists:
        return False
    exp_url, got_url = _norm(expected.get("url")), _norm(r.url)
    if exp_url and got_url and (exp_url in got_url or got_url in exp_url):
        return True
    same_site = _dom(expected.get("url")) and _dom(expected.get("url")) == _dom(r.url or (f"https://{r.domain}" if r.domain else None))
    user = _norm(expected.get("username"))
    got_user = _norm(r.data.get("username"))
    return bool(same_site and user and got_user == user)


async def run_case(case: dict, client: httpx.AsyncClient) -> dict:
    q = parse_input(case["start"]["value"], InputType(case["start"]["type"]))
    results: list[Result] = []
    t0 = time.perf_counter()
    async for ev in investigate(q, modules_for(q.type), client):
        if ev.kind == "module":
            results.extend(ev.payload["results"])
    elapsed = time.perf_counter() - t0
    found = [r for r in results if r.exists]
    hit, miss = [], []
    for e in case["expected"]:
        m = next((r for r in found if matches(e, r)), None)
        (hit if m else miss).append((e, m))
    extra = [r for r in found if not any(matches(e, r) for e in case["expected"])]
    return {
        "id": case["id"], "elapsed": round(elapsed, 1), "results": len(results),
        "unknown": sum(r.exists is None for r in results),
        "recall": f"{len(hit)}/{len(case['expected'])}",
        "hit": [f"{e['platform']} {e.get('username')} <- {m.module} ({m.confirmation})" for e, m in hit],
        "miss": [f"{e['platform']} {e.get('username')} (indice : {e['how']})" for e, _ in miss],
        "extra_confirmed": [f"{r.platform} {r.url} [{r.module}] {r.confirmation}" for r in extra
                            if (r.confirmation or "").startswith("confirmé")],
        "extra_possible": len([r for r in extra if not (r.confirmation or "").startswith("confirmé")]),
    }


async def main(ids: list[str]) -> None:
    discover()
    if not CASES.is_file():
        sys.exit(f"cas de TP introuvables : {CASES} (fichier local, non versionné)")
    cases = json.loads(CASES.read_text(encoding="utf-8"))["cases"]
    async with httpx.AsyncClient(timeout=15, follow_redirects=True) as client:
        for case in cases:
            if ids and case["id"] not in ids:
                continue
            print(json.dumps(await run_case(case, client), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1:]))

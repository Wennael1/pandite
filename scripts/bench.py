"""Banc de bout en bout sur le serveur lancé : durée, niveaux de confirmation, inconnus par cause.

Usage : .\\.venv\\Scripts\\python.exe -m scripts.bench [--url http://127.0.0.1:8765] [cible ...]
Cibles par défaut : une adresse inventée (doit donner 0 trouvé), le profil de démo Gravatar,
un compte de TP. Requêtes réelles : à lancer après chaque lot de modifications, pas dans pytest.
"""
from __future__ import annotations

import argparse
import collections
import json
import secrets
import time

from httpx import Client

DEFAULT_TARGETS = [f"zq.{secrets.token_hex(5)}@gmail.com", "beau@dentedreality.com.au"]


def cause(r: dict) -> str:
    return r.get("status_detail") or "sans détail"  # rempli par le serveur (app/core/status.py)


def run(client: Client, target: str) -> dict:
    t0 = time.perf_counter()
    results, timeouts = [], []
    with client.stream("POST", "/api/search/stream", json={"query": target}, timeout=300) as resp:
        resp.raise_for_status()
        for line in resp.iter_lines():
            m = json.loads(line)
            if m["type"] == "module":
                results += m["results"]
                timeouts += [m["module"] for r in m["results"] if "timeout (" in (r.get("error") or "")]
            elif m["type"] == "confirm":
                for r in results:
                    c = m["confirmations"].get(r["data"].get("_id"))
                    if c:
                        r["confirmation"] = c if isinstance(c, str) else c.get("level")
    found = [r for r in results if r["exists"]]
    levels = collections.Counter((r.get("confirmation") or "?").split(" (")[0] for r in found)
    return {
        "target": target,
        "duration_s": round(time.perf_counter() - t0, 1),
        "results": len(results),
        "found_by_level": dict(levels),
        "confirmed": sorted(f"{r['platform']} [{r['module']}]" for r in found
                            if (r.get("confirmation") or "").startswith("confirmé")),
        "notfound": sum(r["exists"] is False for r in results),
        "unknown_by_cause": dict(collections.Counter(cause(r) for r in results if r["exists"] is None)),
        "modules_timed_out": sorted(set(timeouts)),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8765")
    ap.add_argument("targets", nargs="*")
    args = ap.parse_args()
    with Client(base_url=args.url) as client:
        client.post("/api/terms").raise_for_status()
        for target in args.targets or DEFAULT_TARGETS:
            print(json.dumps(run(client, target), ensure_ascii=False))


if __name__ == "__main__":
    main()

"""Point d'entrée qui valide l'interface avant de lancer Uvicorn."""
import argparse
import os

import uvicorn

from app.core import access


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--compose", action="store_true")
    args = parser.parse_args()
    host = os.environ.get("PANDITE_BIND", "127.0.0.1") if args.compose else args.host
    try:
        access.require_password(host, compose=args.compose)
    except RuntimeError as exc:
        parser.exit(1, f"{exc}\n")
    access.COMPOSE_LOOPBACK = args.compose and host == "127.0.0.1"
    uvicorn.run("app.main:app", host=args.host, port=args.port)


if __name__ == "__main__":
    main()

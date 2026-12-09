"""Vérification de l'adresse d'écoute des lanceurs et d'Uvicorn."""
import argparse
import ipaddress
import os
import sys
from pathlib import Path

from app.core import config

COMPOSE_LOOPBACK = False


def is_loopback(host: str) -> bool:
    if host.lower() == "localhost":
        return True
    address = listener_ip(host)
    if address is None:
        return False
    return (getattr(address, "ipv4_mapped", None) or address).is_loopback


def listener_ip(host: str):
    try:
        return ipaddress.ip_address(host)
    except ValueError:
        return None


def require_password(host: str, *, compose: bool = False) -> None:
    local = host == "127.0.0.1" if compose else is_loopback(host)
    if not local and not config.ACCESS_PASSWORD.strip():
        raise RuntimeError(f"PANDITE_PASSWORD est obligatoire pour écouter hors loopback ({host}).")


def check_uvicorn_cli() -> None:
    """Reconnaît la CLI directe, y compris les arguments conservés par ses workers."""
    entry = Path(sys.argv[0])
    if entry.name not in {"uvicorn", "uvicorn.exe"} and not (
        entry.name == "__main__.py" and entry.parent.name == "uvicorn"
    ):
        return
    parser = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    parser.add_argument("--host", default=os.environ.get("UVICORN_HOST", "127.0.0.1"))
    parser.add_argument("--fd", default=os.environ.get("UVICORN_FD"))
    parser.add_argument("--uds", default=os.environ.get("UVICORN_UDS"))
    args, _ = parser.parse_known_args()
    if args.fd is not None:
        require_password("socket hérité")
    elif not args.uds:
        require_password(args.host)

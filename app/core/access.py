"""Vérification de l'adresse d'écoute des lanceurs et d'Uvicorn."""
import argparse
import ipaddress
import logging
import os
import sys
from pathlib import Path

from app.core import auth, config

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
    local = (host == "127.0.0.1" if compose else is_loopback(host)) and not config.TRUSTED_PROXY
    if local or auth.initialize():
        return
    where = f"derrière un reverse-proxy ({host})" if config.TRUSTED_PROXY else f"hors loopback ({host})"
    if config.ALLOW_NO_PASSWORD:
        logging.getLogger(__name__).warning(
            "Pandite écoute %s sans mot de passe, via PANDITE_ALLOW_NO_PASSWORD=1.", where,
        )
        return
    raise RuntimeError(f"PANDITE_PASSWORD est obligatoire pour écouter {where} "
                       "tant qu'aucun mot de passe n'est enregistré.")


def requires_setup(server: tuple[str, int] | None) -> bool:
    """Garde aussi les démarrages ASGI qui ne passent pas par les lanceurs."""
    if config.ALLOW_NO_PASSWORD:
        return False
    if config.TRUSTED_PROXY:
        return True
    return bool(server and listener_ip(server[0]) is not None and not is_loopback(server[0])
                and not COMPOSE_LOOPBACK)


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

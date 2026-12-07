"""Appels à GHunt (environnement Python 3.12 séparé, en sous-processus) pour une session visiteur."""
from __future__ import annotations

import asyncio
import json
import os
from dataclasses import dataclass

from app.core.config import GHUNT_PYTHON, ROOT
from app.core.sessions import Session

BRIDGE = ROOT / "app" / "ghunt_bridge.py"


def available() -> bool:
    return GHUNT_PYTHON.is_file()


def _env(session: Session) -> dict[str, str]:
    """GHunt range sa session dans le dossier personnel : on lui donne celui du visiteur."""
    home = str(session.ghunt_home.resolve())
    session.ghunt_home.mkdir(parents=True, exist_ok=True)
    # le mot de passe d'accès au serveur ne regarde pas GHunt
    env = {k: v for k, v in os.environ.items() if k != "PANDITE_PASSWORD"}
    return {**env, "HOME": home, "USERPROFILE": home, "PYTHONIOENCODING": "utf-8",
            "PYTHONUTF8": "1", "NO_COLOR": "1", "TERM": "dumb"}


async def _run(args: list[str], session: Session, stdin: bytes | None, timeout: float) -> tuple[int, str]:
    proc = await asyncio.create_subprocess_exec(
        str(GHUNT_PYTHON), *args, env=_env(session),
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
    )
    try:
        out, _ = await asyncio.wait_for(proc.communicate(stdin), timeout)
    except (asyncio.TimeoutError, asyncio.CancelledError):
        proc.kill()
        await proc.wait()
        raise
    return proc.returncode or 0, out.decode("utf-8", errors="replace")


async def login(session: Session, token: str) -> dict:
    """Crée la session GHunt du visiteur à partir du code Companion ou du jeton oauth2_4/…"""
    if not available():
        return {"ok": False, "error": f"GHunt n'est pas installé ({GHUNT_PYTHON} introuvable)"}
    _, out = await _run([str(BRIDGE), "login", str(session.ghunt_creds.resolve())], session,
                        token.encode(), timeout=90)
    try:
        result = json.loads(out.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return {"ok": False, "error": f"réponse inattendue de GHunt : {out[-300:]}"}
    if result.get("ok"):
        session.set_google(result.get("email"), result.get("name"))
    elif "AndroidMasterAuth" in (result.get("error") or ""):
        result["error"] = ("Google a refusé le jeton : il est expiré ou incomplet. "
                           "Recommencez la procédure et collez le code immédiatement.")
    return result


@dataclass
class EmailHunt:
    status: str  # "found" | "not_found" | "not_public" | "session_invalid" | "error"
    data: dict | None = None
    errors: dict | None = None  # parties en échec (ex. {"maps": "..."}) quand le reste a réussi
    output: str = ""


async def email(session: Session, address: str, timeout: float = 80) -> EmailHunt:
    """Lance `ghunt_bridge.py email` (parties isolées) avec la session GHunt du visiteur."""
    _, out = await _run([str(BRIDGE), "email", address], session, None, timeout)
    try:
        result = json.loads(out.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return EmailHunt("error", output=out[-300:])
    status = result.get("status", "error")
    return EmailHunt(status, result.get("data"), result.get("errors") or None,
                     result.get("error") or "")

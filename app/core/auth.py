"""Mot de passe de l'instance et sessions d'accès, indépendants des sessions visiteur."""
import hashlib
import math
import secrets
import time
from contextlib import closing
from dataclasses import dataclass

from app.core import config, store
from app.core.sessions import valid_sid

COOKIE = "pandite_auth"
SHORT_SESSION = 12 * 3600
LONG_SESSION = 30 * 86400
FAILURE_WINDOW = 3600


class AuthError(Exception):
    def __init__(self, status: int, message: str, retry_after: int = 0):
        super().__init__(message)
        self.status = status
        self.retry_after = retry_after


@dataclass(frozen=True)
class State:
    has_password: bool
    enabled: bool
    authenticated: bool


def _derive(password: str, salt: bytes) -> bytes:
    return hashlib.scrypt(password.encode(), salt=salt, n=2**15, r=8, p=3, maxmem=64 * 1024**2)


def _token_hash(token: str | None) -> bytes | None:
    return hashlib.sha256(token.encode()).digest() if valid_sid(token) else None


def _settings(con):
    return con.execute("SELECT salt, password_hash, enabled FROM access_settings WHERE id=1").fetchone()


def _save_password(con, password: str, enabled: bool) -> None:
    salt = secrets.token_bytes(16)
    con.execute("INSERT OR REPLACE INTO access_settings VALUES (1, ?, ?, ?)",
                (salt, _derive(password, salt), enabled))


def initialize() -> bool:
    """Importe le secret d'environnement si la base n'en contient pas encore."""
    with closing(store._connect()) as con, con:
        if _settings(con):
            return True
        if not config.ACCESS_PASSWORD.strip():
            return False
        con.execute("BEGIN IMMEDIATE")
        if not _settings(con):
            _save_password(con, config.ACCESS_PASSWORD, True)
    return True


def state(token: str | None) -> State:
    with closing(store._connect()) as con:
        row = con.execute(
            "SELECT enabled, EXISTS (SELECT 1 FROM access_sessions WHERE token_hash=? AND expires_at>?) "
            "FROM access_settings WHERE id=1", (_token_hash(token), time.time()),
        ).fetchone()
    if row:
        return State(True, bool(row[0]), bool(row[1]))
    if config.ACCESS_PASSWORD.strip() and initialize():
        return state(token)
    return State(False, False, False)


def _issue(con, lifetime: int) -> str:
    token = secrets.token_urlsafe(32)
    con.execute("INSERT INTO access_sessions VALUES (?, ?)", (_token_hash(token), time.time() + lifetime))
    return token


def _check_password(con, settings, password: str, ip: str) -> None:
    now = time.time()
    row = con.execute("SELECT failures, blocked_until FROM access_failures WHERE ip=? AND expires_at>?",
                      (ip, now)).fetchone()
    failures, blocked_until = row or (0, 0)
    if blocked_until > now:
        raise AuthError(429, "Trop de tentatives. Réessayez dans quelques instants.",
                        math.ceil(blocked_until - now))
    salt, expected, _ = settings
    if secrets.compare_digest(_derive(password, salt), expected):
        con.execute("DELETE FROM access_failures WHERE ip=?", (ip,))
        return
    failures += 1
    delay = min(900, 30 * 2 ** min(5, failures - 5)) if failures >= 5 else 0
    now = time.time()
    con.execute("INSERT OR REPLACE INTO access_failures VALUES (?, ?, ?, ?)",
                (ip, failures, now + delay, now + FAILURE_WINDOW))
    con.commit()
    if delay:
        raise AuthError(429, "Trop de tentatives. Réessayez dans quelques instants.", delay)
    raise AuthError(401, "Mot de passe incorrect.")


def _validate_new(password: str, confirmation: str | None) -> None:
    if len(password) < 10 or not password.strip():
        raise AuthError(422, "Le nouveau mot de passe doit contenir au moins 10 caractères.")
    if password != confirmation:
        raise AuthError(422, "Les deux nouveaux mots de passe doivent être identiques.")


def login(password: str, confirmation: str | None, lifetime: int, ip: str, can_create: bool) -> str:
    initialize()
    with closing(store._connect()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        settings = _settings(con)
        if confirmation is not None:
            if settings:
                raise AuthError(409, "Un mot de passe est déjà défini. Actualisez la page.")
            if not can_create:
                raise AuthError(403, "Créez le premier mot de passe depuis le serveur.")
            _validate_new(password, confirmation)
            _save_password(con, password, True)
        else:
            if not settings or not settings[2]:
                raise AuthError(409, "La protection par mot de passe est inactive.")
            _check_password(con, settings, password, ip)
        return _issue(con, lifetime)


def logout(token: str | None) -> None:
    if digest := _token_hash(token):
        with closing(store._connect()) as con, con:
            con.execute("DELETE FROM access_sessions WHERE token_hash=?", (digest,))


def update(token: str | None, ip: str, current: str, *, enabled: bool | None = None,
           new: str | None = None, confirmation: str | None = None) -> str | None:
    initialize()
    with closing(store._connect()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        settings = _settings(con)
        if not settings:
            raise AuthError(409, "Créez d'abord le mot de passe.")
        digest = _token_hash(token)
        if settings[2] and not con.execute(
            "SELECT 1 FROM access_sessions WHERE token_hash=? AND expires_at>?", (digest, time.time()),
        ).fetchone():
            raise AuthError(401, "Connexion requise.")
        if new is not None:
            _validate_new(new, confirmation)
        _check_password(con, settings, current, ip)
        if new is not None:
            _save_password(con, new, bool(settings[2]))
            if digest:
                con.execute("DELETE FROM access_sessions WHERE token_hash<>?", (digest,))
            else:
                con.execute("DELETE FROM access_sessions")
        elif enabled != bool(settings[2]):
            con.execute("UPDATE access_settings SET enabled=? WHERE id=1", (enabled,))
            con.execute("DELETE FROM access_sessions")
            if enabled:
                return _issue(con, SHORT_SESSION)
    return None

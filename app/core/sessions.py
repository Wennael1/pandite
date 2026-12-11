"""Session par navigateur : comptes et clés que CHAQUE visiteur connecte lui-même.

Un cookie `pandite_sid` aléatoire désigne un dossier data/sessions/<sid>/ qui contient :
- keys.json : clés d'API du visiteur ;
- ai.json : configuration et clé de l'assistant IA, chiffrées ensemble ;
- wikimedia_contact : contact Wikimedia du visiteur ;
- google.json : compte Google connecté (email, nom) ;
- terms.json : version et date d'acceptation des conditions d'utilisation ;
- ghunt_home/.malfrats/ghunt/creds.m : session GHunt (GHunt la cherche dans le dossier personnel,
  qu'on redéfinit pour chaque visiteur).

Les modules lisent la session courante via `current_session()` (variable de contexte posée
par l'API avant de lancer les modules) : aucune clé ne passe dans la requête ni dans les résultats.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import secrets
import shutil
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile

from cryptography.fernet import Fernet
from starlette.requests import Request
from starlette.responses import Response

from app.core.config import DATA_DIR, TERMS_VERSION

COOKIE = "pandite_sid"
SID_RE = re.compile(r"^[A-Za-z0-9_-]{43}$")  # token_urlsafe(32) ; empêche toute sortie du dossier
ENCRYPTED = b"fernet:v1:"


def _cipher() -> Fernet:
    if key := os.environ.get("PANDITE_SECRET_KEY"):
        try:
            return Fernet(key.encode("ascii"))
        except ValueError as exc:
            raise RuntimeError("PANDITE_SECRET_KEY doit être une clé Fernet valide.") from exc
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    path = DATA_DIR / "secret.key"
    if not path.exists():
        # Publier un fichier complet sans écraser la clé créée par un autre processus.
        with NamedTemporaryFile(dir=DATA_DIR, delete=False) as tmp:
            tmp.write(Fernet.generate_key())
        try:
            os.link(tmp.name, path)
        except FileExistsError:
            pass
        finally:
            Path(tmp.name).unlink()
    if os.name == "posix":
        path.chmod(0o600)
    return Fernet(path.read_bytes().strip())


def _write_secret(path: Path, value: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    encrypted = ENCRYPTED + _cipher().encrypt(value)
    with NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        tmp.write(encrypted)
    try:
        Path(tmp.name).replace(path)
    finally:
        Path(tmp.name).unlink(missing_ok=True)


def _read_secret(path: Path) -> bytes:
    data = path.read_bytes()
    if data.startswith(ENCRYPTED):
        return _cipher().decrypt(data[len(ENCRYPTED):])
    _write_secret(path, data)  # migration des installations existantes
    return data


def migrate_secrets() -> None:
    _cipher()
    root = DATA_DIR / "sessions"
    root.mkdir(exist_ok=True, parents=True)
    for folder in root.iterdir():
        if valid_sid(folder.name):
            session = Session(folder.name)
            for path in (session._keys_file(), session.ghunt_creds):
                try:
                    _read_secret(path)
                except FileNotFoundError:
                    pass

# clés acceptées dans « Mes comptes » : nom -> (libellé, page où la créer, ce qu'elle apporte).
# Ajouter une clé ici en même temps que le module qui s'en sert.
KEYS = {
    "github": ("Token GitHub", "https://github.com/settings/tokens?type=beta",
               "Retrouver le compte GitHub d'un email via ses commits publics marche sans token, mais GitHub limite "
               "alors tout le serveur à 10 recherches par minute. Avec votre token : 30 par minute, rien que pour vous. "
               "Donnez-lui le minimum de droits : la recherche ne lit que des commits publics."),
    "abuseipdb": ("Clé AbuseIPDB", "https://www.abuseipdb.com/account/api",
                  "Consulter le score d’abus d’une adresse IP et les signalements sur 90 jours."),
    "otx": ("Clé AlienVault OTX", "https://otx.alienvault.com/settings/",
            "Consulter les pulses associés à un domaine ou à une adresse IPv4."),
    "company_sirene": ("Clé INSEE Sirene", "https://portail-api.insee.fr/catalog/all",
                       "Consulter les périodes d’une entreprise et les successions de ses établissements."),
    "epo_ops": ("Accès OEB OPS", "https://developers.epo.org/",
                "Rechercher des publications de brevets par nom de demandeur ou d’inventeur."),
    "opensky_flights": ("Accès OpenSky", "https://opensky-network.org/data/api",
                        "Consulter les vols récents si l’exploitant a activé l’accès après accord d’OpenSky."),
}

OAUTH_KEY_LABELS = {"epo_ops": "Clé consommateur", "opensky_flights": "Identifiant client"}


def new_sid() -> str:
    return secrets.token_urlsafe(32)


def valid_sid(sid: str | None) -> bool:
    return bool(sid and SID_RE.fullmatch(sid))


@dataclass(frozen=True)
class Session:
    sid: str

    @property
    def dir(self) -> Path:
        return DATA_DIR / "sessions" / self.sid

    # --- clés d'API ---
    def _keys_file(self) -> Path:
        return self.dir / "keys.json"

    def keys(self) -> dict[str, str]:
        try:
            return json.loads(_read_secret(self._keys_file()))
        except (FileNotFoundError, ValueError):
            return {}

    def key(self, name: str) -> str | None:
        return self.keys().get(name)

    def set_key(self, name: str, value: str | None) -> None:
        if name not in KEYS:
            raise KeyError(name)
        keys = self.keys()
        if value:
            keys[name] = value
        else:
            keys.pop(name, None)
        _write_secret(self._keys_file(), json.dumps(keys).encode())

    def wikimedia_contact(self) -> str | None:
        try:
            return _read_secret(self.dir / "wikimedia_contact").decode("utf-8")
        except FileNotFoundError:
            return None

    def ai_configuration(self) -> dict | None:
        try:
            return json.loads(_read_secret(self.dir / "ai.json"))
        except FileNotFoundError:
            return None

    def set_ai_configuration(self, value: dict | None) -> None:
        path = self.dir / "ai.json"
        if value is None:
            path.unlink(missing_ok=True)
        else:
            _write_secret(path, json.dumps(value).encode("utf-8"))

    def set_wikimedia_contact(self, value: str | None) -> None:
        path = self.dir / "wikimedia_contact"
        if value is None:
            path.unlink(missing_ok=True)
        else:
            _write_secret(path, value.encode("utf-8"))

    # --- Google / GHunt ---
    @property
    def ghunt_home(self) -> Path:
        return self.dir / "ghunt_home"

    @property
    def ghunt_creds(self) -> Path:
        return self.ghunt_home / ".malfrats" / "ghunt" / "creds.m"

    def load_ghunt_creds(self) -> str:
        return _read_secret(self.ghunt_creds).decode()

    def save_ghunt_creds(self, value: str) -> None:
        _write_secret(self.ghunt_creds, value.encode())

    def google(self) -> dict | None:
        """{"email", "name"} si un compte Google est connecté, sinon None."""
        if not self.ghunt_creds.is_file():
            return None
        try:
            return json.loads((self.dir / "google.json").read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError):
            return {"email": None, "name": None}

    def set_google(self, email: str | None, name: str | None) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        (self.dir / "google.json").write_text(json.dumps({"email": email, "name": name}), encoding="utf-8")

    def forget_google(self) -> None:
        shutil.rmtree(self.ghunt_home, ignore_errors=True)
        (self.dir / "google.json").unlink(missing_ok=True)

    # --- conditions d'utilisation ---
    def terms_accepted(self) -> bool:
        """Le visiteur a accepté la version EN COURS des conditions (usage légal, RGPD)."""
        try:
            data = json.loads((self.dir / "terms.json").read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError):
            return False
        return data.get("version") == TERMS_VERSION

    def accept_terms(self, when: str) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        (self.dir / "terms.json").write_text(json.dumps({"version": TERMS_VERSION, "accepted_at": when}),
                                             encoding="utf-8")

    # --- droit à l'effacement ---
    def erase(self) -> None:
        """Supprime le dossier de session du navigateur, y compris ses contacts et ses clés."""
        if self.dir.exists():
            shutil.rmtree(self.dir)


_current: ContextVar[Session | None] = ContextVar("pandite_session", default=None)


def current_session() -> Session | None:
    return _current.get()


def set_current(session: Session | None):
    """À appeler avant de lancer les modules ; les tâches créées ensuite héritent de la valeur."""
    return _current.set(session)


@dataclass
class _Activity:
    count: int
    idle: asyncio.Event
    erasing: bool = False


class SessionActivity:
    """Un effacement attend la fin des requêtes en cours, y compris les flux de recherche."""

    def __init__(self, app):
        self.app = app
        self.active: dict[str, _Activity] = {}

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or "/api/" not in scope["path"]:
            await self.app(scope, receive, send)
            return
        sid = Request(scope).cookies.get(COOKIE)
        if not valid_sid(sid):
            await self.app(scope, receive, send)
            return
        activity = self.active.get(sid)
        if activity is None:
            activity = self.active[sid] = _Activity(0, asyncio.Event())
        if activity.erasing:
            await Response("Effacement de la session en cours.", status_code=409)(scope, receive, send)
            return
        erasing = scope["method"] == "DELETE" and scope["path"].endswith("/api/me")
        try:
            if erasing:
                activity.erasing = True
                if activity.count:
                    await activity.idle.wait()
            else:
                activity.count += 1
            await self.app(scope, receive, send)
        finally:
            if erasing:
                activity.erasing = False
            else:
                activity.count -= 1
            if not activity.count:
                if activity.erasing:
                    activity.idle.set()
                else:
                    self.active.pop(sid, None)

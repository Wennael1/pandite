"""Session par navigateur : comptes et clés que CHAQUE visiteur connecte lui-même.

Un cookie `pandite_sid` aléatoire désigne un dossier data/sessions/<sid>/ qui contient :
- keys.json : clés d'API du visiteur (GitHub) ;
- google.json : compte Google connecté (email, nom) ;
- terms.json : version et date d'acceptation des conditions d'utilisation ;
- ghunt_home/.malfrats/ghunt/creds.m : session GHunt (GHunt la cherche dans le dossier personnel,
  qu'on redéfinit pour chaque visiteur).

Les modules lisent la session courante via `current_session()` (variable de contexte posée
par l'API avant de lancer les modules) : aucune clé ne passe dans la requête ni dans les résultats.
"""
from __future__ import annotations

import json
import re
import secrets
import shutil
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path

from app.core.config import DATA_DIR, TERMS_VERSION

COOKIE = "pandite_sid"
SID_RE = re.compile(r"^[A-Za-z0-9_-]{43}$")  # token_urlsafe(32) ; empêche toute sortie du dossier

# clés acceptées dans « Mes comptes » : nom -> (libellé, page où la créer, ce qu'elle apporte).
# Seulement les clés qu'un module utilise vraiment (github_email). Ajouter une clé ici en même temps
# que le module qui s'en sert (VirusTotal, AbuseIPDB, GreyNoise : fiche 18 des notes internes).
KEYS = {
    "github": ("Token GitHub", "https://github.com/settings/tokens?type=beta",
               "Retrouver le compte GitHub d'un email via ses commits publics marche sans token, mais GitHub limite "
               "alors tout le serveur à 10 recherches par minute. Avec votre token : 30 par minute, rien que pour vous. "
               "Donnez-lui le minimum de droits : la recherche ne lit que des commits publics."),
}


def new_sid() -> str:
    return secrets.token_urlsafe(32)


def valid_sid(sid: str | None) -> bool:
    return bool(sid and SID_RE.match(sid))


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
            return json.loads(self._keys_file().read_text(encoding="utf-8"))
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
        self.dir.mkdir(parents=True, exist_ok=True)
        self._keys_file().write_text(json.dumps(keys), encoding="utf-8")

    # --- Google / GHunt ---
    @property
    def ghunt_home(self) -> Path:
        return self.dir / "ghunt_home"

    @property
    def ghunt_creds(self) -> Path:
        return self.ghunt_home / ".malfrats" / "ghunt" / "creds.m"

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
        """Supprime tout ce que le serveur garde pour ce navigateur : clés, session Google, accord."""
        shutil.rmtree(self.dir, ignore_errors=True)


_current: ContextVar[Session | None] = ContextVar("pandite_session", default=None)


def current_session() -> Session | None:
    return _current.get()


def set_current(session: Session | None):
    """À appeler avant de lancer les modules ; les tâches créées ensuite héritent de la valeur."""
    return _current.set(session)

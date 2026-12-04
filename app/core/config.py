"""Configuration par variables d'environnement."""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
DATA_DIR = Path(os.environ.get("PANDITE_DATA_DIR", "data"))  # volume Docker en prod

# RGPD (minimisation) : durée de conservation de l'historique des recherches côté serveur, en jours
HISTORY_DAYS = int(os.environ.get("PANDITE_HISTORY_DAYS", "30"))

# mot de passe d'accès (facultatif) : à définir dès que l'outil écoute sur le réseau local (Docker),
# sinon n'importe quel appareil du réseau peut lancer des recherches. Vide = pas de mot de passe.
ACCESS_PASSWORD = os.environ.get("PANDITE_PASSWORD", "")

# version des conditions d'utilisation : la changer redemande l'accord de chaque visiteur
TERMS_VERSION = "2026-12-04"

# GHunt tourne dans son propre environnement Python 3.12 (dépendances incompatibles avec le nôtre)
_default_ghunt = ROOT / ".venv-ghunt" / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
GHUNT_PYTHON = Path(os.environ.get("PANDITE_GHUNT_PYTHON", str(_default_ghunt)))

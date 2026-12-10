"""Configuration par variables d'environnement."""
import os
import sys
from ipaddress import ip_network
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
DATA_DIR = Path(os.environ.get("PANDITE_DATA_DIR", "data"))  # volume Docker en prod

# RGPD (minimisation) : durée de conservation de l'historique des recherches côté serveur, en jours
HISTORY_DAYS = int(os.environ.get("PANDITE_HISTORY_DAYS", "30"))

# Le mot de passe d'environnement initialise la base existante ou neuve une seule fois.
ACCESS_PASSWORD = os.environ.get("PANDITE_PASSWORD", "")
ALLOW_NO_PASSWORD = os.environ.get("PANDITE_ALLOW_NO_PASSWORD") == "1"

# Proxy immédiat autorisé à transmettre l'IP et le schéma (docs/HTTPS.md).
TRUSTED_PROXY = os.environ.get("PANDITE_TRUSTED_PROXY", "").strip()
if TRUSTED_PROXY:
    try:
        network = ip_network(TRUSTED_PROXY, strict=False)
    except ValueError as exc:
        raise ValueError("PANDITE_TRUSTED_PROXY doit être une adresse IP ou un CIDR.") from exc
    if "/" in TRUSTED_PROXY:
        TRUSTED_PROXY = str(network)

# 1 = cookies d'accès et de session toujours marqués Secure.
COOKIE_SECURE = os.environ.get("PANDITE_COOKIE_SECURE") == "1"

# version des conditions d'utilisation : la changer redemande l'accord de chaque visiteur
TERMS_VERSION = "2026-12-10"

# GHunt tourne dans son propre environnement Python 3.12 (dépendances incompatibles avec le nôtre)
_default_ghunt = ROOT / ".venv-ghunt" / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
GHUNT_PYTHON = Path(os.environ.get("PANDITE_GHUNT_PYTHON", str(_default_ghunt)))

#!/usr/bin/env sh
# PANDITE sous Linux / macOS : ./lancer.sh
# 1er lancement : installe l'environnement Python (quelques minutes), puis ouvre le navigateur.
set -e
cd "$(dirname "$0")"
PORT="${PANDITE_PORT:-8765}"

if [ ! -x .venv/bin/python ]; then
  echo "=== Premier lancement : installation (quelques minutes) ==="
  PY=""
  for cand in python3.14 python3.13 python3; do
    if command -v "$cand" >/dev/null 2>&1; then PY="$cand"; break; fi
  done
  if [ -z "$PY" ]; then
    echo "Python 3 est introuvable : installez Python 3.14 (https://www.python.org/downloads/) puis relancez."
    exit 1
  fi
  "$PY" -m venv .venv
  .venv/bin/python -m pip install --upgrade pip -q
  if ! .venv/bin/python -m pip install -r requirements.txt; then
    echo "L'installation des dépendances a échoué : voir le message ci-dessus."
    rm -rf .venv
    exit 1
  fi
  # navigateur invisible utilisé pour lire les avis Google Maps publics (facultatif)
  .venv/bin/python -m playwright install chromium || true
fi

# Les environnements déjà installés doivent aussi pouvoir migrer leurs sessions.
if ! .venv/bin/python -c 'from cryptography.fernet import Fernet' >/dev/null 2>&1; then
  echo "=== Mise à jour des dépendances ==="
  .venv/bin/python -m pip install -r requirements.txt
fi

URL="http://127.0.0.1:$PORT"
echo
echo "=== PANDITE : $URL ==="
echo "Laissez ce terminal ouvert ; Ctrl+C pour arrêter."
echo
# ouvre le navigateur 3 s plus tard, le temps que le serveur démarre
( sleep 3; (xdg-open "$URL" || open "$URL") >/dev/null 2>&1 ) &
exec .venv/bin/python -m app.server --host 127.0.0.1 --port "$PORT"

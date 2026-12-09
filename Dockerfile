# PANDITE : image pour un serveur Debian (docker compose up -d --build).
FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    # données (historique, sessions, cache) dans un volume, hors de l'image
    PANDITE_DATA_DIR=/data \
    # GHunt tourne dans son propre Python 3.12 (dépendances incompatibles avec le nôtre)
    PANDITE_GHUNT_PYTHON=/opt/ghunt/bin/python \
    # chemins partagés : installés en root, lisibles par l'utilisateur non privilégié
    PLAYWRIGHT_BROWSERS_PATH=/opt/ms-playwright \
    UV_PYTHON_INSTALL_DIR=/opt/uv-python

WORKDIR /app

# 1. dépendances principales + Chromium (lecture des avis Google Maps publics)
COPY requirements.txt ./
# libatomic1 : requis par le Node embarqué de Playwright, absent de l'image slim
RUN apt-get update \
 && apt-get install -y --no-install-recommends libatomic1 \
 && rm -rf /var/lib/apt/lists/* \
 && pip install -r requirements.txt \
 && python -m playwright install --with-deps chromium

# 2. GHunt (facultatif côté utilisateur, mais installé ici) dans un Python 3.12 géré par uv
COPY --from=ghcr.io/astral-sh/uv:0.13.13 /uv /usr/local/bin/uv
COPY requirements-ghunt.txt ./
RUN uv venv --python 3.12 /opt/ghunt \
 && uv pip install --python /opt/ghunt/bin/python -r requirements-ghunt.txt

# 3. l'application, exécutée sans les droits root
COPY app ./app
RUN useradd --create-home --uid 1000 pandite \
 && mkdir -p /data && chown pandite:pandite /data
USER pandite
VOLUME ["/data"]

EXPOSE 8765
HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
  CMD python -c "import socket; socket.create_connection(('127.0.0.1', 8765), 3)"
CMD ["python", "-m", "app.server", "--host", "0.0.0.0"]

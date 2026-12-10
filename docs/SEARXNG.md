# Activer SearXNG dans PANDITE

L’écran « Dorks » et le module automatique utilisent l’API de votre instance SearXNG.
Elle transmet les recherches aux moteurs configurés. Le module automatique conserve
les résultats dont le titre ou l’extrait mentionne la cible.

## Docker Compose

À la racine de PANDITE, renseignez ces deux variables dans votre `.env` ou exportez-les
dans le terminal avant de démarrer Compose.

```sh
export PANDITE_SEARXNG_URL=http://searxng:8080
export SEARXNG_SECRET="$(openssl rand -hex 32)"
docker compose --profile searxng up -d --build
```

Le profil utilise [deploy/searxng/settings.yml](../deploy/searxng/settings.yml),
qui active le format JSON. Le service reste sur le réseau privé de Compose.
Pour conserver le même secret entre les démarrages, enregistrez-le dans `.env`.

## Sans Docker

Installez les [prérequis système de SearXNG](https://docs.searxng.org/admin/installation-searxng.html#install-packages).
Pour un essai local, créez un répertoire et un environnement Python dédiés.
Les commandes suivent la [documentation d’installation depuis les sources](https://docs.searxng.org/admin/installation-searxng.html#install-searxng-dependencies).

```sh
mkdir -p /home/node/outils/searxng
cd /home/node/outils/searxng
git clone https://github.com/searxng/searxng searxng-src
/usr/bin/python3 -m venv .venv
.venv/bin/python -m pip install -U pip setuptools wheel pyyaml msgspec typing-extensions pybind11
.venv/bin/python -m pip install --use-pep517 --no-build-isolation -e ./searxng-src
```

Créez un fichier `settings.yml` dans le même répertoire.

```yaml
use_default_settings: true
server:
  bind_address: "127.0.0.1"
  port: 8888
  limiter: false
search:
  formats: [html, json]
```

Démarrez SearXNG au premier plan sur la boucle locale.

```sh
export SEARXNG_SETTINGS_PATH="$PWD/settings.yml"
export SEARXNG_SECRET="$(openssl rand -hex 32)"
.venv/bin/python -m searx.webapp
```

Dans le terminal qui lance PANDITE, exportez `PANDITE_SEARXNG_URL=http://127.0.0.1:8888`
avant de démarrer ou de redémarrer l’application. Vérifiez le format JSON avec
l’[API de recherche](https://docs.searxng.org/dev/search_api.html).

```sh
curl -fsS --data-urlencode 'q="Orvélune Varnétoile"' --data 'format=json' \
  http://127.0.0.1:8888/search
```

`results` peut être vide pour un nom inventé. `unresponsive_engines` indique les
moteurs en échec. Arrêtez l’instance locale avec Ctrl+C dans son terminal.

## Essai du 10 décembre 2026

SearXNG `2026.12.6+4101794` a été installé depuis les sources dans un venv isolé
avec Python 3.13.5. Le serveur local a occupé environ 83 Mio de mémoire résidente
pendant l’essai, mesurés avec `ps`. Les trois requêtes du module automatique
pour « Orvélune Varnétoile » ont renvoyé du JSON HTTP 200. Le module a terminé
sans erreur et sans mention correspondante. DuckDuckGo a renvoyé un CAPTCHA
sur l’une de ces requêtes, puis DuckDuckGo et Google CSE ont tous deux fourni
des résultats pour `example.com`. Le serveur a été arrêté après l’essai.

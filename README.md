# PANDITE · Enquêtes en sources ouvertes

![Accueil de PANDITE en thème sombre, avec détection automatique du type de recherche](docs/captures/accueil.png)

PANDITE est un outil d’OSINT en français à héberger soi-même. Il interroge des sources publiques, recoupe les comptes trouvés et aide à documenter une enquête. **Usage légal uniquement** sur soi-même, avec l’accord explicite de la personne concernée, sur une infrastructure autorisée ou dans le cadre d’un exercice fictif.

## Rechercher

Le mode **Auto** détecte le type d’entrée. Sélectionnez-le manuellement en cas d’ambiguïté. L’écran **Modules** indique les sources disponibles, celles activées par défaut et leurs éventuels prérequis.

| Entrée | Sources et résultats |
| --- | --- |
| **Email** | Profils Gravatar, commits publics GitHub, clés PGP et indices de disponibilité de compte. XposedOrNot indique les noms des fuites connues. GHunt est facultatif. Exemple fictif : `camille@example.invalid`. |
| **Pseudo** | Recherche de profils via WhatsMyName, Maigret et des sources dédiées, dont Bluesky, GitLab, Twitch et Mastodon. Le mode avancé vérifie davantage de sites. Exemple fictif : `camille_exemple`. |
| **Téléphone** | Pays, type de ligne, opérateur connu et fuseaux via les métadonnées de numérotation. Données de blocs ARCEP pour certains numéros français et liens de recherche manuelle. |
| **Domaine / IP** | DNS et reverse DNS, RDAP, certificats, sous-domaines, archives, DNS passif, ASN et géolocalisation approximative. Des index tiers fournissent des observations historiques. Exemple réservé à la documentation : `example.com` ou `192.0.2.42`. |
| **Nom** | Prénom et nom, mot-clé facultatif. Liens de recherche et interrogation de sources publiques comme IdRef, HAL, ORCID, theses.fr ou Wikidata. Les homonymes demandent une vérification. |
| **Entreprise / SIREN** | SIREN ou SIRET avec contrôle de la clé. Pour saisir un nom, forcez le type Entreprise. La résolution automatique demande un nom exact et unique. Registre français, LEI, marchés et annonces d’association via GLEIF, TED, BOAMP, DECP et JOAFE selon les résultats. Exemple de nom inventé : « Atelier Boréal Démo ». |
| **Image** | Fichier, collage ou URL publique. Métadonnées EXIF, XMP et IPTC, lecture du manifeste C2PA, empreintes SHA-256 et dHash, coordonnées GPS et liens de recherche inversée. Selon les données disponibles, calcul local du soleil, météo historique et contexte Wikimedia sur demande. |

### Fiabilité et pivots

Les modules s’exécutent en parallèle. PANDITE peut relancer des pseudos ou des emails découverts et afficher l’origine de ces pivots dans le graphe. Les doublons d’un profil sont fusionnés dans l’interface. Deux modules qui lisent le même profil ou la même source primaire ne valent pas deux sources indépendantes.

- **Confirmé**. Le compte est rattaché à la cible par une source directe ou un recoupement indépendant qui établit le lien.
- **Probable**. Un indice appuie le lien, par exemple un compte déclaré sur Gravatar sans vérification, ou le même pseudo trouvé par des sources indépendantes sur une plateforme.
- **Possible**. Une seule source de profil ou un rattachement faible donne une piste à vérifier.

La carte affiche le motif du classement. Un test de disponibilité, un nom de fuite ou un avatar identique constitue un indice à interpréter. Une absence observée et une source sans réponse ont des états distincts.

## Preuves, historique et rapport

- **Historique**. Liste des recherches par navigateur, avec leur état et leur durée. Rouvrez les résultats conservés sur le serveur, relancez une recherche, supprimez-la ou comparez deux collectes. La comparaison distingue les changements observés des sources bloquées, en panne ou non relancées.
- **Journal d’audit et relecture**. Le journal conserve les exécutions des modules, la durée, les erreurs, les requêtes observées et les reprises du cache. Sur une carte, utilisez **Relire** pour valider un résultat, l’écarter comme faux positif avec un motif ou consigner une note.
- **Captures de preuve**. Depuis une carte, **Capturer** ouvre la page publique avec Playwright côté serveur. PANDITE enregistre le PNG et le HTML, avec horodatage UTC et empreintes SHA-256.
- **Rapport**. Le bouton **+ Rapport** rassemble les éléments de plusieurs recherches dans un dossier. Ajustez l’ordre, la fiabilité et la preuve de chaque ligne, renseignez la fiche de cadrage et la synthèse, puis vérifiez l’aperçu.
- **Exports**. JSON, CSV et coffre Obsidian pour les résultats. Le rapport ajoute PDF et Markdown, avec des options d’expurgation. Le **ZIP de remise** peut inclure le rapport, le dossier, les journaux liés et les captures choisies. Il contient un manifeste, des sommes SHA-256 et `verifier.py`. Après avoir extrait le vérificateur, exécutez `python verifier.py paquet.zip` pour contrôler l’intégrité du paquet hors ligne.

## Personas, outils et dorks

- **Personas**. Générez une identité fictive cohérente avec un pays, une langue et un fuseau, avec nom de famille inventé, parcours, centres d’intérêt, pseudos, suggestions d’adresse et mot de passe généré. La fiche conserve les comptes suivis, enquêtes, notes, date de revue et journal UTC. Le guide OPSEC, la liste de préparation et le contrôle d’exposition aident à suivre son usage. La section **Créer les comptes** propose des liens d’inscription manuelle et permet d’ajouter une ligne de suivi à la fiche.
- **Règles des personas**. Réservez-les aux exercices et usages autorisés. Toute inscription reste manuelle. Sont interdits la création automatique ou en masse de comptes ou de boîtes mail, le contournement de CAPTCHA ou de SMS, les numéros jetables ou officiels, l’identité ou la photo d’une personne réelle, les visages générés par IA et l’aide à l’engagement actif, comme les messages et demandes d’ami.
- **Boîte à outils**. Catalogue filtrable de liens externes par type d’entrée. Il exclut les bases de fuites, les courtiers en données, la reconnaissance faciale, les générateurs de fausses identités et les scanners actifs.
- **Dorks**. Construisez des requêtes à partir de modèles et de filtres comme `site:`, `intitle:` ou `filetype:`, puis copiez-les ou ouvrez le moteur choisi. Une instance SearXNG configurée permet aussi de rechercher dans PANDITE et d’activer les dorks automatiques des modules de recherche compatibles.

### Dossiers et conservation

L’écran **Rapport** permet de créer, renommer, archiver et supprimer des dossiers, et de choisir celui auquel
**+ Rapport** ajoute les résultats. L’ancien dossier de ce navigateur est transféré une seule fois dans **Dossier 1**.

La **Chronologie** réunit les dates des fiches et des recherches liées au dossier, avec leur précision.
Filtrez par cible, source ou type, puis exportez la sélection en CSV ou ajoutez-la au PDF et au Markdown.
Le **Graphe multi-cibles** relie les cibles par indice partagé et donne accès aux fiches par le graphe ou sa liste clavier.
Quand une fiche a le focus, **J/K** ou les flèches changent de fiche et **Entrée** l’ouvre.
Importez un JSON PANDITE ou un ZIP de remise dans un nouveau dossier ou dans un dossier existant. PANDITE vérifie le
manifeste et les empreintes des ZIP. L’import accepte jusqu’à 16 Mio par fichier, 64 Mio après décompression et 400 pièces.

Les résultats et les dossiers sont chiffrés au repos et isolés par session. L’historique paginé conserve jusqu’à 500
recherches. Le quota est de 30 dossiers. `PANDITE_HISTORY_DAYS` (30 jours par défaut) s’applique aux recherches et aux
dossiers, à compter de leur dernière modification ou de leur archivage pour ces derniers.

## Galerie

La recherche, l’historique et le rapport ci-dessous utilisent des données fictives. Les autres écrans sont affichés depuis une instance locale isolée.

| Enquête et suivi | Collecte et outils |
| --- | --- |
| ![Cartes de résultats avec un compte confirmé, un probable et un possible](docs/captures/resultats.png)<br>**Résultats** · Niveaux de confiance et sources. | ![Analyse d’un dessin synthétique et affichage des empreintes](docs/captures/image.png)<br>**Image** · Analyse d’un fichier de démonstration. |
| ![Dossier à gauche et aperçu du rapport à droite](docs/captures/rapport.png)<br>**Rapport** · Dossier ordonné et aperçu avant export. | ![Formulaire Dorks renseigné avec un pseudo fictif et example.com](docs/captures/dorks.png)<br>**Dorks** · Constructeur et requête générée. |
| ![Historique avec une ligne fictive et le panneau de comparaison](docs/captures/historique.png)<br>**Historique** · Réouverture et comparaison des recherches. | ![Catalogue des outils avec catégories et liste de liens](docs/captures/outils.png)<br>**Outils** · Catalogue de ressources par catégorie. |
| ![Fiche d’un persona généré avec le catalogue Créer les comptes](docs/captures/personas.png)<br>**Personas** · Fiche fictive et inscriptions manuelles. | ![Modules classés par type d’entrée avec leurs prérequis](docs/captures/modules.png)<br>**Modules** · Sources, état et prérequis. |
| ![Formulaire de connexion par mot de passe](docs/captures/connexion.png)<br>**Connexion** · Accès à une instance protégée. | ![Page Mes comptes avec les intégrations Google et Wikimedia](docs/captures/mes-comptes.png)<br>**Mes comptes** · Intégrations facultatives. |
| ![Conditions d’utilisation et règles de traitement des données](docs/captures/mentions-legales.png)<br>**Conditions** · Usages et données personnelles. | ![Résultats affichés en thème clair](docs/captures/resultats-clair.png)<br>**Thème clair** · Résultats de la même enquête fictive. |
| ![Chronologie de deux cibles fictives et graphe de leur pseudo commun](docs/captures/chronologie.png)<br>**Chronologie** · Dates sourcées et indices partagés. | |

| Accueil mobile | Résultats mobiles |
| --- | --- |
| <img src="docs/captures/accueil-mobile.png" alt="Accueil mobile avec le formulaire et le menu inférieur" width="260"> | <img src="docs/captures/resultats-mobile.png" alt="Synthèse mobile des résultats et du pivot relancé" width="260"> |

## Installation

Installez Python 3.14 de préférence, puis ouvrez le dossier du dépôt.

- **Windows**. Double-cliquez sur [`lancer.bat`](lancer.bat). Au premier lancement, il crée l’environnement virtuel et installe les dépendances, puis ouvre PANDITE.
- **Linux**. Lancez `./lancer.sh` depuis le dépôt. Le script prépare également l’environnement au premier démarrage.
- Les deux lanceurs ouvrent `http://127.0.0.1:8765` par défaut. Gardez le terminal ouvert pendant l’utilisation.

Pour démarrer manuellement sous Linux :

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m playwright install chromium
.venv/bin/python -m app.server --host 127.0.0.1 --port 8765
```

Chromium est utilisé notamment pour les captures de preuve, les rapports PDF et les avis Google Maps publics.

### Docker Compose

Depuis le dépôt, copiez [`.env.example`](.env.example) en `.env` et renseignez les réglages de l’instance avant de la démarrer.

```sh
cp .env.example .env
docker compose up -d --build
```

Compose publie le port 8765 sur la boucle locale par défaut. Pour un accès LAN, définissez `PANDITE_BIND` sur l’IP LAN du serveur et configurez le mot de passe. Les données persistent dans le volume `pandite-data`. L’image inclut Chromium et un environnement Python 3.12 séparé pour GHunt. Le guide HTTPS décrit le profil Caddy facultatif et la configuration avec un proxy existant. [Guide HTTPS](docs/HTTPS.md)

## Configuration

Compose lit `.env`. Pour un lancement manuel, définissez les variables dans l’environnement du processus.

| Variable | Rôle |
| --- | --- |
| `PANDITE_PASSWORD` | Mot de passe initial, importé seulement si aucun mot de passe n’est enregistré. Le serveur stocke un hachage scrypt. Sur la boucle locale, la page **Connexion** permet aussi de créer le premier mot de passe. |
| `PANDITE_ALLOW_NO_PASSWORD` | `1` autorise explicitement le démarrage sans mot de passe hors boucle locale ou derrière un proxy. À réserver au cas où seul votre poste peut atteindre le port. |
| `PANDITE_BIND`, `PANDITE_PORT` | Adresse et port publiés par Compose (défauts `127.0.0.1` et `8765`). `lancer.sh` lit aussi `PANDITE_PORT`. En lancement manuel, utilisez `--host` et `--port`. |
| `PANDITE_HISTORY_DAYS` | Durée de conservation côté serveur, 30 jours par défaut pour l’historique. Elle borne aussi la durée du cache. |
| `PANDITE_COOKIE_SECURE` | `1` ajoute l’attribut `Secure` aux cookies. La terminaison TLS se configure séparément. |
| `PANDITE_TRUSTED_PROXY` | Adresse IP ou CIDR du proxy autorisé à transmettre l’IP du visiteur et le schéma HTTPS. |
| `PANDITE_SECRET_KEY` | Clé Fernet facultative. Sans valeur, PANDITE génère `secret.key` dans le répertoire de données. |
| `PANDITE_DATA_DIR`, `PANDITE_DB` | Répertoire de données (`data/` en local, `/data` dans l’image) et chemin SQLite facultatif (`pandite.db` dans ce répertoire par défaut). |
| `PANDITE_CONTACT` | Contact de secours de l’opérateur pour Wikidata, Wikipédia et Wikimedia Commons. Le contact saisi dans **Mes comptes** est prioritaire. |
| `PANDITE_MASTODON_INSTANCES` | Jusqu’à cinq domaines d’instances Mastodon, séparés par des virgules. |
| `PANDITE_SEARXNG_URL`, `SEARXNG_SECRET` | URL de base de SearXNG et secret du service Compose facultatif. Pour le profil fourni, renseignez `http://searxng:8080` et le secret dans `.env`, puis utilisez `docker compose --profile searxng up -d`. |
| `PANDITE_GHUNT_PYTHON` | Chemin de l’interpréteur Python dédié à GHunt. En local, le chemin par défaut pointe vers `.venv-ghunt`. |

### Mes comptes

- **Google (GHunt)**. Connectez uniquement un compte à vous. L’interface décrit le parcours GHunt Companion dans Firefox. Le jeton donne un accès étendu au compte. Préférez un compte dédié. En local, GHunt demande un environnement Python 3.12 distinct, avec [`requirements-ghunt.txt`](requirements-ghunt.txt).
- **GitHub**. Le jeton facultatif relève le quota de la recherche dans les commits publics.
- **Wikimedia**. Renseignez un contact pour les modules Wikimedia si l’instance ne fournit pas de contact de secours.
- **Sécurité**. Gérez le mot de passe de l’instance. Les clés et identifiants de services sont rattachés à la session du navigateur et les secrets sont chiffrés sur le serveur.

## Intégration MCP

Claude Code et Claude Desktop peuvent interroger une instance PANDITE en cours d’exécution. Le [guide MCP](docs/MCP.md) couvre l’installation, l’accord d’utilisation et le traitement des résultats.

## Cadre légal et RGPD

- Le serveur exige l’acceptation des conditions d’utilisation avant une recherche ou une analyse d’image. Cet accord avec l’outil s’ajoute à l’autorisation requise pour la recherche. Respectez le périmètre convenu et les conditions des sources.
- PANDITE ne lance aucun scan actif de ports, de répertoires ou de vulnérabilités. Il consulte des sources publiques et des index existants. L’empreinte web, désactivée par défaut, lit directement des pages publiques du domaine lorsqu’elle est sélectionnée.
- Aucune base de données de fuites ni aucun mot de passe divulgué. XposedOrNot signale seulement les noms des fuites connues associées à une adresse.
- L’historique est purgé après la durée configurée et les caches expirés sont supprimés. Les images analysées sont traitées en mémoire. Le bouton **Effacer toutes mes données** supprime les données de la session sur l’instance et tous ses dossiers. Les exports déjà téléchargés restent à gérer séparément.
- Les conditions intégrées à l’instance sont disponibles sur `/mentions-legales`. Les demandes d’accès, d’opposition ou d’effacement s’adressent à l’hébergeur de l’instance.

## Développement

Avec un environnement virtuel et les dépendances de [`requirements-dev.txt`](requirements-dev.txt), les tests hors ligne se lancent depuis la racine. Sous Windows, utilisez `.\.venv\Scripts\python.exe` à la place de `.venv/bin/python`.

```sh
.venv/bin/python -m pytest -q
.venv/bin/python -m scripts.captures_readme
```

Le script de captures démarre un serveur local sur le port 3109, utilise un répertoire temporaire, intercepte la recherche et arrête le serveur en fin de parcours. Il requiert Chromium pour Playwright. Les captures sont enregistrées dans `docs/captures/`.
L’option `--rapport-seul` régénère uniquement la capture de la chronologie et du graphe à partir d’un dossier fictif.

| Commande | Usage |
| --- | --- |
| `.venv/bin/python -m scripts.audit_ui --url http://127.0.0.1:8765` | Audit d’accessibilité axe-core sur un serveur local de développement sans authentification. Ajoutez `--mobile` pour le format 390 × 844. |
| `.venv/bin/python -m scripts.check_tools` | Vérifie les liens du catalogue en réseau. `--json` produit un rapport structuré. |
| `.venv/bin/python -m scripts.bench --url http://127.0.0.1:8765 camille_exemple` | Sur un serveur de développement sans authentification, mesure la durée, les niveaux et les erreurs. Le banc interroge des sources réelles. Indiquez explicitement une cible d’exercice autorisée. |

### Architecture

FastAPI sert l’API et l’interface HTML, CSS et JavaScript. Le moteur diffuse les résultats en NDJSON, avec une limite de temps par module. SQLite conserve l’historique, les résultats, les dossiers, les journaux et les caches. Le [registre](app/core/registry.py) découvre automatiquement les fichiers Python de [`app/modules/`](app/modules/).

Pour ajouter un module, créez un fichier dans ce dossier. Le décorateur déclare les entrées, le délai et, si nécessaire, un compte ou une clé via `account=`.

```python
import httpx

from app.core.models import InputType, Query, Result
from app.core.registry import module


@module(name="exemple", inputs={InputType.DOMAIN}, timeout=5, enabled=False)
async def run(query: Query, client: httpx.AsyncClient) -> list[Result]:
    return [
        Result(
            module="exemple",
            platform="Démonstration",
            exists=True,
            category="info",
            data={"domaine_saisi": query.value},
        )
    ]
```

## Limites connues

- Les quotas, blocages anti-robots, erreurs réseau et changements d’API réduisent la couverture. Les pseudos réutilisés et les homonymes peuvent produire des faux positifs.
- Le numéro et l’IP donnent des informations de numérotation ou de réseau. La géolocalisation d’IP reste approximative et les observations des index peuvent être anciennes.
- Les réseaux sociaux peuvent retirer les métadonnées d’image. PANDITE lit les manifestes C2PA sans les vérifier. Les marqueurs d’IA, indices de retouche et similarités visuelles demandent un examen humain.
- Les résultats rouverts viennent du navigateur qui a effectué la recherche. La surveillance planifiée est hors périmètre.

## Licence

Le code est publié sous licence [PolyForm Strict 1.0.0](LICENSE.md), qui autorise les usages non commerciaux selon ses conditions. Les ressources tierces conservent leurs licences respectives. [Ressources embarquées](app/resources/README.md)

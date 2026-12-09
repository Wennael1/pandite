# PANDITE — outil OSINT en français (pseudo, email, téléphone, domaine, image)

**PANDITE is a self-hosted French OSINT tool: enter a username, email, phone number, name, domain, IP or image and it finds linked public accounts, checks them against each other and limits false positives.**

PANDITE est un outil d'**OSINT** (renseignement en sources ouvertes) à héberger soi-même. On lui donne un **pseudo**, une **adresse email**, un **numéro de téléphone**, un **nom**, un **domaine**, une **adresse IP** ou une **image**. Il interroge des dizaines de sources publiques en parallèle, relance les pistes trouvées (pivots) et classe chaque compte en *confirmé*, *probable* ou *possible*, avec la raison.

Le nom vient des types d'entrée : **P**seudo, **A**uto (détection du type), **N**om, **D**omaine, **I**mage, **T**éléphone, **E**mail.

> **Usage légal uniquement** : recherche sur soi-même, sur des personnes qui ont donné leur accord, CTF et TP d'OSINT. Voir [Cadre légal](#cadre-légal).

## Aperçu

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/accueil-sombre.png">
  <img src="docs/images/accueil-clair.png" alt="Page d'accueil de PANDITE : champ de recherche avec détection automatique du type d'entrée" width="800">
</picture>

Résultats d'une recherche de pseudo (personne fictive, données inventées) : fiche, graphe des pivots, comptes classés par niveau de confiance.

<img src="docs/images/resultats.png" alt="Résultats d'une recherche sur le pseudo fictif corvid42 : fiche, graphe des pivots et cartes des comptes" width="800">

Le rapport d'investigation tiré du dossier, en aperçu avant téléchargement :

<img src="docs/images/rapport.png" alt="Aperçu du rapport d'investigation : synthèse exécutive, périmètre et méthode, faits établis" width="800">

<details>
<summary>Autres écrans : accord sur les conditions, « Mes comptes »</summary>

<br>

<img src="docs/images/accord.png" alt="Fenêtre d'accord sur les conditions d'utilisation, affichée avant toute recherche" width="800">

<img src="docs/images/comptes.png" alt="Page « Mes comptes » : connexion facultative d'un compte Google pour GHunt et d'un token GitHub, avec ce que chacun apporte" width="800">

</details>

## Fonctionnalités

- **Pseudo** : recherche sur des centaines de sites (WhatsMyName, Maigret, user-scanner), comptes archivés via la Wayback Machine, lecture des bios (« AKA », emails publiés), comparaison d'avatars.
- **Email** : Gravatar, GitHub (commits), clés PGP, Keybase, présence dans des fuites connues (noms des fuites seulement, jamais de mot de passe), GHunt pour les comptes Google (optionnel).
- **Téléphone** : validation, opérateur d'origine, attribution ARCEP, liens de recherche.
- **Nom** : entreprises et mandats, liens de recherche ciblés.
- **Domaine / IP** : DNS et MX, RDAP/WHOIS, certificats (crt.sh), sous-domaines et historique du site. La case « Empreinte web » contacte directement le site pour lire ses technologies et ses fichiers publics (`robots.txt`, `security.txt`, sitemap).
- **Image (IMINT / GEOINT)** : métadonnées EXIF, position GPS → adresse, liens de cartes, recherche inversée (Google Lens, Yandex, Bing, TinEye). Rien n'est enregistré.
- **Moins de faux positifs** : un compte n'est « confirmé » que s'il est relié par une preuve (même email, preuve signée, lien croisé…). Les règles sont décrites dans [`app/core/investigation.py`](app/core/investigation.py).
- **Rapport d'investigation** : synthèse, périmètre et méthode, faits établis avec chronologie, hypothèses à confirmer, recommandations, journal des sources (date de consultation et lien vers les archives web). Aperçu dans le navigateur, téléchargement en PDF ou en Markdown.
- **Interface web** en français : fiche de la personne, graphe des pivots, onglets par niveau de confiance, historique, export JSON.
- **Modulaire** : un module = un fichier dans [`app/modules/`](app/modules/).

## Démarrage rapide

### Windows

1. Installez [Python 3.14](https://www.python.org/downloads/) si ce n'est pas déjà fait.
2. Double-cliquez sur **`lancer.bat`** à la racine du dossier.
   - Au premier lancement, il installe tout ce qu'il faut (quelques minutes).
   - Ensuite, il démarre l'outil et ouvre le navigateur sur <http://127.0.0.1:8765>.
3. Laissez la fenêtre noire ouverte pendant l'utilisation. Fermez-la pour arrêter l'outil.

### Linux / macOS

```sh
./lancer.sh
```

Même fonctionnement : installation au premier lancement, puis ouverture du navigateur. Ctrl+C pour arrêter.

L'outil n'écoute que sur votre machine (`127.0.0.1`) : il n'est pas accessible depuis le réseau.

## Utilisation

1. **Accepter les conditions** : à la première visite, une fenêtre rappelle les usages autorisés. Cochez la case puis « Accepter et continuer ». Rien ne fonctionne avant cette étape.
2. **Lancer une recherche** : tapez un pseudo, un email, un numéro, un nom (« Jean Dupont »), un domaine ou une IP, puis **Rechercher**. Le type est détecté automatiquement ; les boutons au-dessus du champ (Pseudo, Nom, Email…) permettent de le forcer. Pour une image, glissez-la dans la page ou collez-la (Ctrl+V).
3. **Lire les résultats** :
   - **Confirmés** : comptes reliés à la cible par une preuve (même email, lien croisé, même avatar…). La raison est indiquée sur chaque carte.
   - **Possibles** : un compte existe sous ce nom, mais rien ne prouve qu'il s'agit de la même personne.
   - **Infos** : DNS, opérateur, fuites connues (noms seulement), etc. **Pistes** : liens de recherche à ouvrir vous-même.
   - **Non trouvés** : sites qui n'ont pas le compte. Les sites qui n'ont pas répondu (blocage, délai) sont regroupés en bas de l'onglet **Tous**, sous « Sans réponse ».
   - Le **graphe** montre comment la recherche est passée d'une piste à l'autre (pivots).
4. **Aller plus loin** :
   - **Mode avancé pour les pseudos** : environ 690 sites au lieu des principaux, plus lent.
   - **Historique** : réaffiche une recherche précédente de l'analyse en cours. **Nouvelle analyse** repart d'une page blanche.
   - Le bouton **JSON** télécharge les résultats bruts.
5. **Faire un rapport** :
   - Cochez les cartes à garder. Le dossier rassemble tout ce qui est coché, sur toutes vos recherches, et reste dans le navigateur d'une visite à l'autre.
   - Le bouton **Rapport** de la barre du haut ouvre ce dossier à tout moment, sans relancer de recherche. Pour chaque ligne, vous fixez le niveau de confiance et la preuve du lien ; la synthèse et l'analyse sont pré-remplies et modifiables.
   - **Aperçu** ouvre le rapport dans un onglet ; **Télécharger le PDF** le génère sur le serveur (Chromium, hors ligne) ; **Markdown** donne un fichier `.md` à retoucher.
6. **Mes comptes** (en haut à droite) : facultatif, chaque connexion y est expliquée.
   - **Google** (GHunt) : dit si un email cache un compte Google et lit son profil public (identifiant, nom, photo, avis Maps, agenda public). Utilisez un compte créé pour l'occasion : le jeton donne accès à presque tout le compte.
   - **Token GitHub** : relève la limite de recherche d'un compte GitHub par email (10 recherches par minute pour tout le serveur sans token, 30 par minute pour vous avec).
   - C'est aussi là que se trouve **Effacer toutes mes données**.

## Installation manuelle

Pour installer à la main. Prérequis : Python 3.14 (et Python 3.12 pour GHunt, facultatif).

```powershell
git clone <adresse-du-depot> pandite
cd pandite
py -V:3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m playwright install chromium

# Facultatif : GHunt (comptes Google), dans un environnement séparé
py -V:3.12 -m venv .venv-ghunt
.\.venv-ghunt\Scripts\python.exe -m pip install -r requirements-ghunt.txt
```

Sous Linux ou macOS, remplacez `.\.venv\Scripts\python.exe` par `.venv/bin/python`.

## Lancement

```powershell
.\.venv\Scripts\python.exe -m app.server --host 127.0.0.1 --port 8765
```

Puis ouvrez <http://127.0.0.1:8765>. Arrêt : Ctrl+C dans le terminal.

## Sur un serveur (Docker)

Pour un serveur Debian ou toute machine avec Docker, accessible depuis votre réseau local :

```sh
cp .env.example .env    # puis éditez .env
docker compose up -d --build
```

Dans `.env` :

- `PANDITE_BIND` : l'adresse **LAN** du serveur (ex. `192.168.1.20`) pour ouvrir l'outil aux appareils du réseau local. Par défaut `127.0.0.1` (le serveur seulement). N'utilisez pas `0.0.0.0` sur une machine exposée à Internet.
- `PANDITE_PASSWORD` fournit le mot de passe initial de la page `/connexion`. Pandite l'enregistre avec scrypt dans SQLite si aucun mot de passe n'existe. Vous pouvez aussi le créer sur `/connexion` après un démarrage sur `127.0.0.1`, puis changer le mot de passe ou la protection dans **Mes comptes → Sécurité**. Les sessions durent 12 heures, ou 30 jours avec « Rester connecté 30 jours ». Utilisez HTTPS pour chiffrer le mot de passe et le cookie sur le réseau.
- `PANDITE_ALLOW_NO_PASSWORD=1` autorise le démarrage hors loopback sans mot de passe enregistré et affiche un avertissement dans les logs. Réservez ce réglage au cas où seul votre PC atteint le port. La protection reste désactivée jusqu'à la création d'un mot de passe dans **Mes comptes → Sécurité**. Par défaut, le démarrage hors loopback exige un mot de passe initial ou déjà enregistré.
- `PANDITE_HISTORY_DAYS` : durée maximale de conservation de l'historique et des caches par session (30 jours par défaut).
- `PANDITE_SECRET_KEY` : clé Fernet facultative. Au premier lancement, PANDITE génère par défaut `secret.key` dans le répertoire de données (`data/` en local, `/data` dans Docker), avec les droits `0600` sous Unix. Conservez cette clé avec les données pour retrouver les clés API et les sessions Google après restauration.

L'image contient Chromium (avis Google Maps, rapports PDF) et GHunt dans son propre Python 3.12. Les données (historique, sessions, cache) sont dans le volume Docker `pandite-data`.
Pour un lancement manuel depuis un environnement Python existant, installez les dépendances à jour avec `python -m pip install -r requirements.txt` avant la première migration.

### SearXNG et onglet Dorks

Pour activer la recherche SearXNG, ajoutez ces réglages à votre `.env` :

```dotenv
PANDITE_SEARXNG_URL=http://searxng:8080
SEARXNG_SECRET=<clé générée avec openssl rand -hex 32>
```

```sh
docker compose --profile searxng up -d --build
```

Le service SearXNG communique avec PANDITE sur le réseau privé de Compose, sans port publié. Il accède aux moteurs publics en sortie, qui reçoivent les requêtes. Le réglage versionné dans `deploy/searxng/settings.yml` active la réponse JSON.

L’onglet **Dorks** propose des modèles de présence publique et des liens vers les moteurs externes, ouverts par le navigateur. Après acceptation des conditions, le bouton **Rechercher avec SearXNG local** lance une seule requête via PANDITE. Le parcours de recherche automatique en lance au plus trois par cible. Seules les mentions de la cible dans un titre ou un extrait sont retenues, avec le niveau « possible ».

Avec `PANDITE_SEARXNG_URL` vide, le module affiche « non configuré » et l’onglet permet toujours de construire, copier et ouvrir les requêtes dans les moteurs externes.

## Tests

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest -q          # hors ligne
.\.venv\Scripts\python.exe -m pytest -q -m live  # contre les vrais sites
```

## Cadre légal

PANDITE ne lit que des informations **publiques**. Il ne contient aucune base de mots de passe, n'envoie rien à la personne recherchée (pas de réinitialisation de mot de passe ni de code de vérification) et ne contourne aucune connexion.

PANDITE utilise des sources publiques (DNS, RDAP, certificats, Shodan InternetDB, archives web). Le périmètre exclut les scans de ports, de répertoires et de vulnérabilités. L'empreinte web est désactivée par défaut. Une fois cochée, elle contacte directement le site et lit sa page d'accueil ainsi que ses fichiers publics standard.

Rechercher une personne reste encadré par la loi (en France : RGPD, loi Informatique et Libertés, articles 226-18, 223-1-1, 226-4-1 et 323-1 du Code pénal…). Vous êtes responsable de l'usage que vous en faites : soi-même, personnes consentantes, CTF, exercices pédagogiques.

Ce que l'application met en place :

- **Accord obligatoire** avant toute recherche, analyse d'image, récupération d'icône ou connexion à Google. Le serveur vérifie l'accord et le redemande quand les conditions changent (`TERMS_VERSION` dans [`app/core/config.py`](app/core/config.py)).
- **Page [/mentions-legales](app/static/mentions-legales.html)** : usages autorisés et interdits, textes applicables, données gardées.
- **Conservation limitée**. L'historique et les caches par session expirent au plus tard après 30 jours (`PANDITE_HISTORY_DAYS`). La purge tourne au démarrage puis toutes les heures.
- **Droit à l'effacement**. Le bouton « Effacer toutes mes données » supprime l'historique, les caches de la session (y compris les adresses issues de l'analyse d'image), les clés, la session Google, l'accord et le dossier conservé dans le navigateur.

## Contribuer

Les signalements de bugs et suggestions (issues) sont bienvenus. Pour une pull request, sachez que le code reste sous la licence ci-dessous. Pour ajouter une source, créez un fichier dans `app/modules/` et respectez les règles de confirmation de `app/core/investigation.py`. Testez sur des comptes fictifs ou publics de démonstration, jamais sur de vraies personnes sans leur accord.

## Licence

PANDITE est sous licence [PolyForm Strict 1.0.0](LICENSE.md). Le code est public, mais ce n'est **pas** une licence open source :

- **Autorisé** : utiliser l'outil gratuitement pour un usage **non commercial** (usage personnel, étude, recherche, enseignement, associations, établissements publics).
- **Interdit sans accord écrit de l'auteur** : tout usage commercial, la modification du code, la redistribution (copie, publication d'une version dérivée, revente, hébergement comme service).

Pour toute autre utilisation, contactez l'auteur. Les données tierces embarquées gardent leur propre licence : voir [`app/resources/README.md`](app/resources/README.md) (WhatsMyName, CC BY-SA 4.0).

## Mots-clés

OSINT, outil OSINT français, recherche par pseudo, recherche par email, recherche par numéro de téléphone, username search, email lookup, phone lookup, reverse image search, EXIF, GEOINT, IMINT, WHOIS, RDAP, sous-domaines, CTF, cybersécurité, FastAPI, Python.

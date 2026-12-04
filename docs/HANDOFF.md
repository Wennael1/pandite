# Passation — PANDITE (état au 2026-11-30)

Document pour reprendre le travail avec une autre IA (Codex, Gemini, Claude…) ou un humain.
Lire d'abord `CLAUDE.md` (périmètre légal, règles, décisions), puis ce fichier, puis `docs/PLAN_DEBAT.md`
(plan en 15 tâches issu d'un débat de 7 agents) et `docs/tasks/` (une fiche par tâche restante).

## Règles non négociables
- Usage légal : soi-même, personnes consentantes, CTF, TP. Aucune base de fuites avec mots de passe,
  aucun module « bruyant » (reset de mot de passe, code de vérification envoyé à la cible),
  aucun contournement de connexion, aucun scan actif de la cible. Comptes et clés = ceux du visiteur
  (page « Mes comptes »). Accord sur les conditions d'utilisation exigé par le serveur avant toute recherche.
- Ne pas inventer d'API : tester chaque source pour de vrai avant de l'intégrer.
- Minimum de faux positifs : un compte n'est « confirmé » que selon les règles de
  `app/core/investigation.py` (docstring en tête). Toute nouvelle source doit s'y conformer.
- Tests sur des comptes fictifs de TP ou publics de démonstration. Les cas de TP restent LOCAUX
  (`data/tp_cases.json`, ignoré par git) : aucune donnée de persona, de compte de test ni du propriétaire
  dans le dépôt (tests et docs utilisent des valeurs inventées : oldnick42, nickb_1, persona.a@example.com…) ;
  **ne pas lancer GHunt sur de vraies personnes** (beau@dentedreality.com.au est une vraie personne :
  Gravatar oui, GHunt non).

## Lancer
```
py -V:3.14 -m venv .venv ; .\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
py -V:3.12 -m venv .venv-ghunt ; .\.venv-ghunt\Scripts\python.exe -m pip install -r requirements-ghunt.txt
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8765
.\.venv\Scripts\python.exe -m pytest -q          # hors ligne, ~6 s, doit rester vert
.\.venv\Scripts\python.exe -m pytest -q -m live  # vrais sites
.\.venv\Scripts\python.exe -m scripts.bench      # banc de bout en bout (serveur lancé)
.\.venv\Scripts\python.exe -m scripts.eval_tp    # rappel sur les cas de TP
```

## Architecture
- `app/core/` : `inputs.py` (détection du type), `models.py` (Query, Result, Pivot), `registry.py`
  (un module = un fichier dans `app/modules/` avec `@module`), `runner.py`, `investigation.py`
  (vague 1 -> relance des pivots -> confirmation), `status.py` (cause des inconnus, catégorie),
  `tasks.py` (sous-tâches annulées), `http.py` (contexte SSL partagé, retry), `store.py` (SQLite :
  cache, quotas, site_health, historique par session), `sessions.py` (cookie par navigateur, clés),
  `ghunt.py` + `app/ghunt_bridge.py` (GHunt dans un venv Python 3.12 séparé).
- Modules : dns_mx, crtsh, ip_info, phone_info, name_links, gravatar, lastpass, ghunt, user_scanner,
  github_email, xposedornot, wmn (+ wmn_all en mode avancé).
- Front : `app/static/` (index.html + app.js + style.css, sans dépendance externe ; comptes.html).
  Flux NDJSON : `start`, `module`, `pivots`, `confirm` (niveaux + état des pivots + `incomplete`), `done`.

## Fait (tâches 1 à 10 du plan, toutes commitées, tests verts)
1. Boucle asyncio débloquée (contexte SSL partagé, exécuteur 128 threads) : 55 s -> ~40-50 s, plus de module en timeout.
2. Annulation garantie des sous-tâches, exceptions visibles, état par pivot.
3. Marqueur `live`, banc `scripts/bench.py`, évaluation `scripts/eval_tp.py`.
4. Confirmation confirmé / probable / possible avec raison (faille « source sans pseudo » corrigée).
5. Pivots validés, relances : seuls les trouvés affichés + compteurs, retry Gravatar/LastPass, `incomplete`.
6. `status_detail` (timeout, blocked, network, action_required, quota, error) et `category` (account, info, link).
7-8. Page : fiche personne, onglets par niveau, inconnus groupés, bandeaux, mobile.
9. SQLite (cache, quotas, site_health, historique par visiteur, GET /api/history).
10. github_email (commits -> login, source directe) et xposedornot (noms de fuites seulement).

## Fait ensuite (plan 2, docs/PLAN_DEBAT_2.md)
- Tâche 4 (partielle) : `app/core/wayback.py` (CDX `url*` ~1 s au lieu de ~18 s avec matchType+filter+collapse)
  et module `wayback` (pseudo) : comptes archivés, renommage TikTok (oldnick42 -> newnick42), emails « [at] » et
  « AKA » des pages archivées en pivots. Pas encore : résultats tardifs / budget global, Reddit « bloqué ».
- Tâche 3 (partielle) : `app/core/profile_text.py` (emails obfusqués, AKA) ; les emails publiés (pivots forts)
  sont relancés sur le parcours email (2 max) ; source directe sur un email publié = « probable ».
- Correctif : création concurrente de la base SQLite (« database is locked »).
- eval_tp : oldnick42 0/8 -> 1/8 (TikTok newnick42 confirmé). nickc99 0/5 : la chaîne part de 9GAG,
  injoignable (empreinte TLS) ; depuis Xx_EXEMPLE99_xX, l'archive Reddit donne persona.b@example.com.
- Module `ninegag` (curl_cffi, imitation Chrome autorisée par le propriétaire) : bio, AKA ; relances sur 2 sauts.
  eval_tp : nickc99 0/5 -> 2/5 (9GAG + Reddit archivé), oldnick42 1/8.
- `app/core/maps.py` (Playwright, autorisé) : avis Google Maps publics, nom affiché et niveau Local Guide,
  fusionnés dans le résultat GHunt ; emails/AKA des avis en pivots.
- Reste du plan 2 : avatars (dHash), Maigret, lecteurs de profil, téléphone (ARCEP), domaine (RDAP, contacts),
  nom (candidats). Voir docs/tasks/2-*.

- Page `/image` (IMINT/GEOINT, `app/core/imint.py`) : EXIF, GPS -> adresse (Nominatim, 1 req/s, cache 30 j),
  liens de cartes, empreinte dHash, recherche inversée (Google Lens, Yandex, Bing, TinEye). Rien n'est enregistré.
  Idées venues d'OSINT Industries (pas d'IMINT chez eux) : carte des traces, frise chronologique, exports
  PDF/Excel, entrée « portefeuille crypto » (cas BNB du TP) -> à faire.
- Compteur « N modules actifs » cliquable : liste des modules par type d'entrée.

## Problèmes connus (à traiter en priorité)
- **Trop de « possibles » sur une adresse très utilisée** : test@gmail.com -> 543 possibles (user_scanner +
  un compte par fuite XposedOrNot). Piste : ne créer un compte depuis une fuite que s'il est corroboré
  (sinon rester dans le résultat info), et/ou replier les possibles par module. Voir `docs/tasks/00-bruit-possibles.md`.
- **Rappel nul sur les cas de TP** (`scripts/eval_tp`) : oldnick42 0/8, nickc99 0/5. Causes mesurées :
  compte TikTok @oldnick42 supprimé (il faut la Wayback Machine), 9GAG absent de WhatsMyName et bloque les clients
  non navigateur (empreinte TLS -> curl_cffi), signature Reddit de WhatsMyName périmée, pas de lecture des bios
  (« AKA … »), pas de comparaison d'avatars. Voir `docs/tasks/16-cas-tp.md`.
- Durée 40-50 s, surtout user_scanner (sites lents) : la tâche 13 (sauter les sites toujours en panne) doit la réduire.
- Partie Google Maps de GHunt cassée côté Google (endpoint 400) : seuls les liens sont donnés.
- Quota GitHub sans token partagé par tout le serveur (10/min) : le banc l'épuise vite.

## Reste à faire
Fiches détaillées dans `docs/tasks/` (prêtes à coller dans une issue GitHub ou à donner à une IA) :
11 Maigret, 12 ancres d'identité (Keybase, GitHub, avatar), 13 santé des sites, 14 réglages + Dockerfile,
15 export / recherche par nom / RDAP, 16 cas de TP (Wayback, bios, avatars, 9GAG), 00 bruit des possibles,
puis SearXNG + onglet Dorks, modules à clé (VirusTotal, AbuseIPDB, GreyNoise), lecture des avis Google Maps
(Playwright, accord du propriétaire requis : +150 Mo).

Méthode attendue pour chaque tâche : tester la source en vrai, coder, tests hors ligne + live, banc,
commit (un par tâche), mettre à jour CLAUDE.md si une décision change.

## Mise à jour 2026-12-01 : domaine (sites, ports) + audit des 6 sections

- `app/modules/exposure.py` (domaine / IP) : ports ouverts, technologies, CVE, autres sites sur la même IP,
  domaines liés, WHOIS. **Passif uniquement** (Netlas sans clé + Shodan InternetDB, cache 24 h). Au-delà de
  50 voisins sur l'IP : signalé comme CDN / mutualisé. Sur le réseau de développement, shodan.io est coupé
  (connexion réinitialisée) : Netlas seul répond, InternetDB s'ajoute ailleurs.
- `app/modules/site_history.py` (domaine) : ce qu'était le site année par année (titres de 8 captures Wayback,
  périodes regroupées, alerte si un titre n'a aucun rapport avec le site actuel = ancien propriétaire possible)
  + sous-domaines actifs avec IP (HackerTarget hostsearch, ~50 req/jour sans clé).
- `imint.fetch_image` : protection SSRF (adresses publiques seulement à chaque redirection), flux coupé à 15 Mo,
  `MAX_IMAGE_PIXELS` 50 Mpx.
- Interface : libellés français des champs (`FIELD_LABEL` dans app.js), assets en `?v=6`.
- **Plan suivant : `docs/PLAN_3.md`** (audit des 6 sections par agents, 10 tâches prioritaires 3-01…3-10,
  refonte visuelle, noms proposés). Détails : `docs/PLAN_3_design.md`, `docs/PLAN_3_audits.json`.
  3-01 (SSRF) est fait en partie ; 3-02/3-03/3-04 sont couverts en partie par exposure + site_history.

## Mise à jour 2026-12-01 (2) : 7 modules PLAN_3 intégrés + renommage PANDITE

Nouveaux modules (agents, worktrees refusés par l'environnement → exécutés dans le dépôt, intégrés à la main) :
- rdap (domaine/IP) ; pgp_keys + keybase (+ app/core/pgp.py) ; maigret + maigret_all ;
  phone_info (is_example, opérateur d'origine) + phone_links + phone_arcep (+ app/resources/phone_directories.json) ;
  name_companies (+ app/core/names.py) ; subdomains + web_fingerprint + domain_dorks ;
  xposedornot (quotas réels, breach-analytics) + app/core/breach_catalog.py.
- Règles d'investigation ajoutées : (g) preuve Keybase signée (compte confirmé, preuve probable) ;
  fuite seule = « non corroboré » (reste dans l'info, n'est plus un compte) ; late_results (fuites corroborées
  envoyées à la fin). DOMAIN_ALIASES += twitchtracker.com→twitch.tv.
- status.py : INFO_MODULES += phone_arcep, rdap, exposure, site_history, subdomains, web_fingerprint, name_companies ;
  LINK_MODULES += phone_links, domain_dorks.
- Nom PANDITE : initiales des types (Pseudo Auto Nom Domaine Image Téléphone Email). Assets ?v=7.
- Tests : 218 passés. e2e OK (python.org 35 s à cause de crtsh lent ; email/phone/name/ip rapides).

### Reste pour l'interface (fiches dédiées, pas bloquant)
- renderPhoneCard (fiche Numéro), onglet Candidats pour les noms, sous-domaines cliquables, badge data.alerte.

## Mise à jour 2026-12-01 (4) : refonte visuelle (PLAN_3_design)

- style.css réécrit : système de tokens, thèmes clair ET sombre (bouton dans la barre, mémorisé dans
  localStorage pandite-theme, data-theme sur <html> ; auto = préférence système). Plus de .bg-glow ni de
  backdrop-filter. Couleurs par niveau de confiance (ok/maybe/none) distinctes de l'ambre de la marque.
- Statut = couleur + FORME + mot (✓ Confirmé, ◐ Possible, ℹ Info, – Non trouvé, ? Sans réponse) via .status::before.
- Accueil : cartes de type (type-cards) avec le nombre de modules, cliquables (forcent le type). Le bruit
  (Non trouvés / Sans réponse) est visuellement discret dans le résumé.
- Accessibilité : role=radio + aria-checked sur les types, role=tablist/tab + aria-selected sur les onglets,
  zone aria-live (#aria-progress) annonçant « recherche terminée », :focus-visible, prefers-reduced-motion,
  tabular-nums. Raccourcis : « / » et Ctrl+K (focus recherche), Échap.
- « Mes comptes » GELÉE : sa propre copie figée comptes.css (?v=1) ; comparaison Playwright before/after =
  pixels identiques. style.css ne l'affecte plus.
- Correctif : [hidden]{display:none!important} (sinon display:flex/grid sur .banner/#profile défaisait hidden).
- Assets ?v=9. 218 tests passent. Vérifié au navigateur : accueil clair + sombre, recherche domaine, 0 erreur JS.
- NON fait (reporté, plus lourd) : onglets dédiés Infra/Chronologie/Carte/Graphe d'entités, fusion image.html,
  barre d'onglets mobile en bas. Le graphe reste l'étoile actuelle.

## Mise à jour 2026-12-04 : conformité, publication, déploiement

- Mode offensif retiré (scan actif) ; accord obligatoire sur les conditions (require_terms dans main.py),
  /mentions-legales, historique purgé après PANDITE_HISTORY_DAYS jours, DELETE /api/me (effacement).
- Dépôt public, licence PolyForm Strict 1.0.0 (LICENSE.md) ; aucune donnée personnelle ni cas de TP versionné
  (data/tp_cases.json reste local).
- Mot de passe facultatif PANDITE_PASSWORD (HTTP Basic) + en-têtes de sécurité (tests/test_access.py).
- « Mes comptes » : seule la clé GitHub est proposée (les autres n'avaient aucun module).
- Même fond / même thème sur toutes les pages : style.css partout, comptes.css réduit, theme.js commun.
- Déploiement : Dockerfile (Python 3.14 + Chromium + GHunt en 3.12 via uv, utilisateur non root, volume /data),
  docker-compose.yml + .env.example (écoute LAN via PANDITE_BIND). **Build non testé** : Docker absent du poste.
- lancer.bat / lancer.sh ; CI GitHub Actions (pytest hors ligne, Python 3.14).
- Reste : tâches docs/tasks/ (11 à 18, 00), dont SearXNG + onglet Dorks et modules à clé (VirusTotal…).

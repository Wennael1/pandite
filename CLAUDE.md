Projet : outil OSINT personnel, usage légal uniquement (recherche sur moi-même, personnes consentantes, CTF).

Périmètre v1 :
- Entrées : email, pseudo, numéro de téléphone.
- Moteurs : holehe (email), maigret (pseudo), ignorant (téléphone), utilisés comme bibliothèques Python et enveloppés dans des modules au format de sortie unique (plateforme, existe oui/non, données publiques). Modules maison : Gravatar (API publique) et vérification DNS/MX du domaine de l'email.
- Avant de coder : vérifie l'état de maintenance de holehe, maigret et ignorant (dernier commit, issues ouvertes) et dis-moi si l'un d'eux est inutilisable.
- Backend : FastAPI, modules exécutés en parallèle (asyncio) avec timeout par module ; historique des recherches et cache dans SQLite.
- Front : page HTML servie par FastAPI, tableau des résultats, graphe en étoile (sélecteur au centre, comptes trouvés autour), export JSON.
- Déploiement : Dockerfile + docker-compose, écoute uniquement en LAN.
- Architecture modulaire : ajouter un module = ajouter un fichier, sans toucher au cœur.

Entrées et fonctions ajoutées (décidé le 2026-11-30) :
- Entrées ajoutées : IP / domaine, et nom + prénom (+ mot-clé après une virgule ou un mot non alphabétique). Détection auto : voir app/core/inputs.py ; l'interface interroge /api/detect (une seule logique). Domaine nu deviné seulement pour les extensions de pays et génériques courantes (« jean.dupont » reste un pseudo, .dupont étant une extension de marque) ; « john.dev » est lu comme domaine.
- Entrée « Entreprise / SIREN » ajoutée le 2026-12-09 : SIREN (9 chiffres) ou SIRET (14), collés ou groupés 3-3-3(-5), clé de Luhn vérifiée (exception La Poste : SIRET 356000000… valide si la somme des chiffres est un multiple de 5) ; nom d'entreprise libre seulement via le type forcé, résolu en SIREN uniquement s'il désigne une seule entreprise au nom exact. Un téléphone (0 initial, +33, groupé par deux) n'est jamais lu comme SIREN ; un numéro collé à 9 chiffres dont la clé tombe juste l'est (forcer « Téléphone »). Modules company_* (statut « info », sans clé, testés le 2026-12-09) : registre (API Recherche d'entreprises), GLEIF (LEI, mère / filiales), TED (marchés européens attribués), BOAMP (avis citant le SIREN), DECP (marchés dont elle est titulaire), JOAFE (annonces d'association).
- ipwho.is n'accepte pas de nom d'hôte (404) : pour un domaine, on résout ses IP puis on les interroge (4 max).
- IP / domaine : ipwho.is (géoloc, FAI, ASN), reverse DNS (PTR), DNS complet (A, AAAA, MX, NS, TXT, CNAME, SOA, CAA), crt.sh.
- Nom + prénom : générateur de liens uniquement (moteurs, dorks, réseaux sociaux, annuaires), aucune requête envoyée.
- Téléphone : infos phonenumbers (opérateur, type de ligne, fuseaux, zone).
- Email : LastPass (vérification de disponibilité).
- Pseudo : score de confiance (haute / moyenne / basse selon le nombre de signaux), mode simple (~50 grandes plateformes) / avancé, vérifs dédiées Twitch, X, TikTok, YouTube (à tester avant intégration).
- Exclus (compte requis ou contraire aux CGU) : tout le volet Google connecté (People, Drive, Calendar, Photos), l'extension de capture de cookies, la géoloc Wi-Fi via une clé API tierce.
- Ordre : DNS complet, infos téléphone, crt.sh, Gravatar/LastPass, pseudo, puis les nouvelles entrées. Un commit par module testé.
- Vérifs dédiées par plateforme : inutiles, la version actuelle de WhatsMyName couvre déjà TikTok (oEmbed), GitHub (API), YouTube (@), Twitch et X. fxtwitter est cassé (404 sur @NASA). Le GraphQL interne de Twitch (Client-ID de twitch.tv) est écarté. Pour YouTube, le cookie de consentement est envoyé.
- WhatsMyName (testé le 2026-11-30, 2 comptes connus + 2 pseudos inventés par site, mode simple) : 20/43 parfaits, 0 faux positif / faux négatif, le reste « inconnu » (anti-bot 403, signatures périmées, ou injoignables depuis le réseau de dev : Steam, lichess, Roblox, Imgur, Chess.com). Instagram retiré du mode simple (faux négatif : la page de connexion contient le texte d'absence). HudsonRock exclu (base de fuites). Mode avancé sur « torvalds » : 690 sites en 65 s, 58 trouvés.

Extension v2 (décidée le 2026-11-30 avec le propriétaire) — objectif : analyse complète et rapide d'une personne, quasi sans faux positif :
- Remplace l'exclusion « compte requis » ci-dessus : chaque visiteur peut connecter SES comptes (Google pour GHunt, clé GitHub ; VirusTotal / AbuseIPDB / GreyNoise / Telegram seulement quand leur module existera : une clé n'est proposée dans « Mes comptes » que si un module s'en sert). Stockés par session navigateur côté serveur, jamais partagés entre visiteurs ; sans compte, le module renvoie « connexion / clé requise » avec un lien vers la page de connexion.
- Google : GHunt (AGPL, maintenu, dépendances figées httpx<0.28 / pillow<11) dans un environnement Python 3.12 séparé, appelé en sous-processus (`ghunt email … --json`). Connexion via l'extension GHunt Companion (code base64 collé). Proposée à la 1re visite (bandeau oui / plus tard) et pendant une recherche Gmail sans session. Le jeton maître donne accès à presque tout le compte : recommander un compte dédié.
- GHunt (testé le 2026-11-30 avec un compte de test) : la version PyPI 2.3.4 plante sur certains profils ; on installe le commit GitHub 5ee8939 (requirements-ghunt.txt). La partie Google Maps de GHunt est cassée (Google ne renvoie plus de JSON) : app/ghunt_bridge.py appelle GHunt partie par partie pour que profil, Play Games et agenda restent disponibles ; seul le lien vers les avis Maps est donné. Extension Companion : Firefox uniquement (Manifest V2) ; un jeton ne sert qu'une fois.
- Fuites : uniquement le NOM des fuites où apparaît un email (XposedOrNot, sans clé). Jamais de mot de passe ni de base volée ; pas de « version VPN » (un VPN ne rend pas légal l'usage de données volées). Confirmé par le propriétaire le 2026-12-09 : XposedOrNot reste dans le parcours général (un agent « juriste » proposait de le retirer, refusé).
- Dorks : SearXNG auto-hébergé (Docker) pour les dorks automatiques, résultats gardés seulement si le nom / pseudo apparaît dans le titre ou l'extrait ; plus un onglet « Dorks » avancé (constructeur, modèles, plusieurs moteurs).
- Sources à ajouter (recherche du 2026-11-30) : maigret (remplace Sherlock), user-scanner (remplace holehe ; un « oui » doit être confirmé par une autre source), socid-extractor (profils trouvés -> identifiants, comptes liés), API GitHub (emails des commits), Bluesky, Mastodon, Keybase, clés PGP (keys.openpgp.org), Wayback CDX, Shodan InternetDB, RDAP, mailcat, Instaloader (profil public sans connexion).
- Écartés : holehe et ignorant (abandonnés), SpiderFoot (2023), Osintgram / Toutatis (connexion Instagram, risque de bannissement), h8mail (mots de passe), social-analyzer (faux positifs).
- Fiabilité : pivots automatiques (email -> pseudos -> profils -> nouveaux pseudos / emails) ; un compte est « confirmé » seulement si au moins 2 sources indépendantes concordent (compte lié, même avatar, même nom), sinon « possible ».
- Pivots et confirmation (app/core/investigation.py, fait le 2026-11-30) : vague 1, puis relance de 4 pseudos max (Gravatar d'abord, début d'adresse email en dernier) sur les modules de pseudo, puis confirmation : « confirmé » = source directe (GHunt, Gravatar, LastPass) ou 2 modules indépendants sur la même plateforme (même pseudo si connu) ; sinon « possible ». Test : beau@dentedreality.com.au -> X, GitHub, Gravatar confirmés par recoupement Gravatar + WhatsMyName.
- user-scanner (fait) : modules bruyants jamais lancés ; test@gmail.com -> 81 sites, adresse inventée -> 0.
- Ordre : détection (fait) ; sessions + page « Mes comptes » ; GHunt ; maigret / user-scanner / socid-extractor + pivots + confirmation ; API gratuites ; SearXNG + onglet Dorks ; modules à clé.

- Décisions du propriétaire (2026-11-30) : imitation d'empreinte TLS de Chrome (curl_cffi) autorisée pour LIRE des pages publiques de profil bloquées (9GAG…), jamais pour se connecter ; Playwright + Chromium autorisé pour lire les avis Google Maps publics.

Décisions du propriétaire (2026-12-09), recherche dans notes-internes/recherche-2026-12-09/SYNTHESE.md :
- Boîte à outils : page /outils, liens choisis dans OSINT4ALL (start.me) classés par type d'entrée. Jamais de base de fuites, de courtier en données, de reconnaissance faciale, de générateur de fausse identité ni de scan actif.
- Sock puppets : remplace l'exclusion « outils de faux comptes » ci-dessus. Autorisés : guide OPSEC ; identité fictive réaliste et complète, cohérente pays / fuseau / langue (nom, naissance, ville, métier, parcours, intérêts, pseudos, suggestions d'adresse à créer soi-même, mot de passe généré localement) — personas v2 décidés le 2026-12-09, la v1 « visiblement fictive » jugée trop pauvre par le propriétaire ; persona réutilisable sur plusieurs enquêtes (comptes, enquêtes, notes, date de revue, journal UTC) ; assistant pas à pas de mise en place ; contrôle d'exposition du pseudo et de l'adresse par PANDITE. Interdits : création de comptes ou de boîtes mail automatique ou en masse, contournement CAPTCHA / SMS, numéros jetables, numéros officiels (sécurité sociale, pièce d'identité, carte, IBAN), photo ou identité d'une personne réelle, visage généré par IA, aide à l'engagement actif (messages, demandes d'ami).
- Ordre : boîte à outils, sources personnes (Bluesky, Mastodon, dates des ID, hash d'avatars, Docker Hub, dev.to), preuve et fiabilité, personas, puis domaine / image / registres.
- Code : Codex (`codex exec`, compte ChatGPT Team admin de l'association) écrit chaque module à partir d'une fiche ; Claude relit le diff, lance les tests et commite. Sous Windows, Codex tourne sans bac à sable (`--dangerously-bypass-approvals-and-sandbox`, accord du 2026-12-09) : toujours sur une branche propre, sans `--search` pour coder, avec les garde-fous en tête de fiche (jamais `data/`, ni commit / push / reset, ni installation). La recherche web de Codex reste en lecture seule.

Fait le 2026-12-09 (branche refonte/lots-securite, détail : notes-internes/CHECKLIST.md) :
- Accès : page /connexion (scrypt, anti-force brute), secrets chiffrés (data/secret.key), cache isolé par session, téléchargements épinglés sur l'IP vérifiée, aucune requête externe avant l'accord.
- Interface : charte app/static/theme.css (Inter + JetBrains Mono auto-hébergées), menu commun app/static/shell.js ; Historique / Rapport / Modules = écrans /historique, /rapport, /modules (app/static/ecrans.css ; anciennes ancres /#historique… redirigées). Historique : liste du serveur (GET /api/history, recherches annulées marquées, DELETE /api/history/{id}) ; résultats complets gardés dans le navigateur pour « Rouvrir ». Rapport : ordre, niveau et preuve gardés avec chaque élément du dossier (localStorage), aperçu en direct sans photo ni appel tiers. Modules : compte ou clé déclaré par le module (`@module(account=…)`).
- Sources personnes ajoutées : Bluesky (profil, recherche par nom, anciens pseudos plc.directory), Mastodon (date depuis l'ID), Docker Hub et GitLab (empreinte d'email du Gravatar = confirmation forte), dev.to, Codeberg, Hacker News, Hugging Face, Chess.com, Lichess, Kick, Twitch (ivr.fi), Telegram, Arctic Shift (Reddit) ; nom + prénom : HATVP, décès INSEE (matchID), IdRef, theses.fr, HAL, ORCID, Wikidata (exige PANDITE_CONTACT, politique User-Agent de Wikimedia). Écartés : Stack Exchange et StackOverflow de WhatsMyName (recherche par nom partiel = faux positifs).
- Domaine / IP (passif) : pDNS Mnemonic + Robtex, RIPEstat, urlscan (recherche seule), GreyNoise community, Tor, PeeringDB, Tranco, Common Crawl, CIRCL ipasnhistory, favicon mmh3 lu dans la Wayback, MTA-STS / TLS-RPT / BIMI / DKIM ; états DNS NXDOMAIN / NODATA / erreur distincts. Non faits : HackerTarget analytics (aucun résultat vérifiable), FOFA (injoignable), modules à clé OTX / AbuseIPDB / VirusTotal (aucune clé pour tester).
- Entreprise / SIREN : registre, GLEIF, TED, BOAMP, DECP, JOAFE (statut « info »). Non faits sans compte : Sirene successions, OEB, BALO, RNA.
- Image : XMP / IPTC / C2PA lu (non vérifié), marqueurs IA, soleil local, ELA / quantification / vignette (indices), météo Open-Meteo et Wikipedia / Commons sur clic.
- Preuve : journal d'audit, validé / faux positif avec motif, notes, fiche de cadrage, CSV / Obsidian, comparaison de recherches, capture Playwright + SHA-256, ZIP de remise vérifiable (verifier.py). Pas de surveillance planifiée (rejetée).
- Personas v2 (voir ligne Sock puppets) ; nom de famille inventé, jamais tiré d'une liste de vrais noms.

Fait le 2026-12-10 / 11 (branche suite/cles-searxng, fusionnée dans main) :
- Modules à clé AbuseIPDB et AlienVault OTX (clé de chaque utilisateur dans Mes comptes). VirusTotal écarté : les indicateurs consultés sont analysés par le service (contraire à « aucun scan actif »).
- SearXNG sans Docker (~/outils/searxng, 127.0.0.1:8888) ; activer brave, bing, startpage, mojeek, yahoo (DuckDuckGo et Google CSE bloquent vite). Dorks automatiques en requêtes simples : Bing / Yahoo ignorent les groupes OR. Dorks par numéro de téléphone.
- Assistant IA : chaque utilisateur branche sa propre clé (Anthropic, OpenAI, Mistral, compatible OpenAI / Ollama) ; envoi seulement sur clic, aperçu, version expurgée par défaut, journal par empreinte. Pas de connexion par abonnement (claude.ai / ChatGPT) : contraire à leurs conditions.
- Serveur MCP « pandite » (app/mcp_server.py, docs/MCP.md) pour piloter PANDITE depuis Claude Code / Codex avec le compte de l'utilisateur.
- Audit complet de l'interface (15 points corrigés, docs/AUDIT-INTERFACE.md).

Environnement :
- Passation (pour reprendre avec une autre IA) : notes-internes/HANDOFF.md, plan complet notes-internes/PLAN_DEBAT.md, fiches de tâches notes-internes/tasks/ (dossier local, ignoré par git).
- Tests : `.\.venv\Scripts\python.exe -m pytest -q` (hors ligne, ~5 s) ; `-m live` pour les tests qui interrogent de vrais sites. Banc de bout en bout (serveur lancé) : `python -m scripts.bench` ; évaluation sur les cas de TP : `python -m scripts.eval_tp` (cas dans data/tp_cases.json, LOCAL et ignoré par git).
- Audit de l'interface (serveur lancé) : `.venv/bin/python -m scripts.audit_ui [--mobile]` (axe-core, requirements-dev.txt) ; Lighthouse : `cd ~/outils/webtools && CHROME_PATH=~/.cache/ms-playwright/chromium_headless_shell-*/chrome-headless-shell-linux64/chrome-headless-shell npx lighthouse http://localhost:3100/ --chrome-flags=--no-sandbox` (SEO bas voulu : noindex). Skills web installés : frontend-design, webapp-testing, web-design-guidelines, accessibility, performance, web-quality-audit, modern-web-guidance.
- Sous Linux : `.venv/bin/python -m pytest -q` pour les tests hors ligne, `.venv/bin/python -m scripts.bench` pour le banc de bout en bout et `.venv/bin/python -m scripts.eval_tp` pour les cas de TP.
- Plan de finition issu du débat multi-agents du 2026-11-30 (15 tâches) : socle (boucle asyncio, annulation, tests) -> confiance serveur (confirm, pivots, causes) -> interface -> SQLite -> couverture (GitHub, XposedOrNot, Maigret, ancres) -> santé des sites -> réglages/Dockerfile -> export/nom/RDAP.
- Dev : Windows 11, PowerShell, à la racine du dépôt, venv local `.venv` (Python 3.13). Lancer via `.\.venv\Scripts\python.exe`.
- Dev sous Linux : à la racine du dépôt, créer le venv avec `python3 -m venv .venv`, puis lancer Python via `.venv/bin/python`.
- Prod : Docker sur serveur Debian (image python slim Debian). Pas de dépendance spécifique Windows.

État des moteurs (vérifié le 2026-11-16, test réel sous Python 3.13) :
- maigret 0.6.6 : maintenu (commit 2026-11-13). Fonctionne (top 50 sites : 22 trouvés, 12 inconnus).
- holehe 1.61 : plus de commit depuis 2024-09, 123 issues. 122 modules, seulement ~41 répondent ; ~70 rate-limit/erreur ; des faux positifs sont probables.
- ignorant 1.2 : plus de commit depuis 2023-12, 3 modules seulement (amazon, instagram, snapchat). instagram renvoie « existe » pour un numéro fictif, donc un faux positif.
- holehe sur de vraies adresses : distingue bien les cas (les « oui » de test@example.com ne réapparaissent pas ; adresse Gmail inventée : 0 oui). Faux négatifs non vérifiés.
- ignorant : décision du propriétaire, module activé par défaut malgré sa fiabilité limitée.
- Conséquence : le résultat « existe » est tri-état (oui / non / inconnu) pour représenter les rate-limits et les erreurs.

Sources gratuites ajoutées au périmètre (sans compte, testées le 2026-11-16) :
- Domaine de l'email : crt.sh (historique des certificats, JSON), RDAP via rdap.org (whois), DNS SPF/DMARC (dnspython), Shodan InternetDB (internetdb.shodan.io, ports et vulnérabilités connues des IP du domaine, sans clé).
- Pseudo : Sherlock (maintenu), WhatsMyName (wmn-data.json, 691 sites, dépôt archivé, à embarquer en local).
- Résultats trouvés : Wayback Machine (API `available`) pour les URLs de profils.
- Exclus : HIBP, dehashed (fuites, payants), Censys et CriminalIP (compte requis), outils de faux comptes.

Hors périmètre : bases de données de fuites, toute requête nécessitant d'être connecté à un compte.

Conformité légale (décidée le 2026-12-04) :
- Aucun mode offensif ni scan actif (ports, répertoires, audit HTTP, vérification de takeover) : retirés, à ne pas réintroduire.
- Accord sur les conditions d'utilisation obligatoire avant toute recherche ou analyse d'image (vérifié par le serveur, `require_terms` dans app/main.py) ; page /mentions-legales.
- Accès : la page /connexion utilise un mot de passe haché avec scrypt et modifiable dans Mes comptes, avec `PANDITE_ALLOW_NO_PASSWORD=1` pour autoriser l'écoute hors loopback sans mot de passe quand seul le PC du propriétaire atteint le port (décision du propriétaire du 2026-12-09) et les en-têtes Referrer-Policy no-referrer, nosniff et X-Frame-Options DENY.
- Déploiement : Dockerfile + docker-compose.yml (PANDITE_BIND = adresse LAN, 127.0.0.1 par défaut), lanceurs lancer.bat / lancer.sh, CI GitHub (.github/workflows/tests.yml). Le build Docker n'a pas encore été testé (Docker absent du poste de dev).
- RGPD : historique supprimé après PANDITE_HISTORY_DAYS jours (30 par défaut), cache expiré purgé, bouton « Effacer toutes mes données » (DELETE /api/me).
- Aucune donnée personnelle dans le dépôt : ni adresses ni comptes du propriétaire, ni comptes de test ou personas de TP. Les cas de TP restent dans data/tp_cases.json (ignoré par git) ; tests et docs n'utilisent que des valeurs inventées.

Méthode :
1. Crée un CLAUDE.md qui reprend ce périmètre et ces règles.
2. Propose l'arborescence et le plan d'implémentation, puis attends ma validation avant d'écrire le code.
3. Avance module par module et teste chacun avant de passer au suivant.
4. N'invente pas d'API ni de comportement de site : si tu n'es pas sûr, teste ou demande-moi.
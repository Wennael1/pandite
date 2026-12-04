Arbitrage fondé sur les mesures convergentes des experts et sur une vérification directe du code. J'ai relu investigation.py : la ligne 101 `user is None or _username(o) is None or ...` produit bien le faux « confirmé » décrit dans fiab-2. tag() ne conserve que via (un texte), sans la force ni le domaine du pivot. user_scanner.py rétablit les __init__ d'httpx (l.19-24), avec CONCURRENCY=40, DEADLINE=45 et ensure_future + asyncio.wait sans annulation.

Ordre retenu :
1. le socle, c'est-à-dire la boucle asyncio débloquée (la cause racine des 176 inconnus et de la perte de Gravatar et LastPass), l'annulation propre et des tests stables avec un banc de bout en bout qui sert de critère à chaque lot ;
2. la logique de confiance côté serveur (confirm, pivots, causes des inconnus), car tout le reste en dépend ;
3. l'affichage, qui consomme seulement ces champs serveur et ne réimplémente jamais confirm() en JS ;
4. un stockage SQLite unique (cache, quotas, santé des sites, historique), qui précède les sources à quota ;
5. la couverture (GitHub par commits, XposedOrNot, Maigret, Keybase/GitHub, avatar) ;
6. les réglages qui n'ont de sens qu'après remesure (collision, timeouts, lancement anticipé des pivots), en conditions proches de la prod (Dockerfile).

Conflits tranchés :
- patch SSL global au processus (perf-1), pas limité à la durée de run (sinon course entre modules) ;
- exécuteur de 128 threads ;
- une seule table site_health pour noise-1 et fiab-6 ;
- exception à fiab-2 : deux sources liées à l'email, sans pseudo, sur le même domaine se confirment mutuellement ; une source sans pseudo ne confirme jamais un résultat de pivot ;
- timeouts de Gravatar et LastPass laissés à 15 s avec une relance ; à revoir seulement si le banc le justifie après le correctif de la boucle.

## 1. Débloquer la boucle asyncio : contexte SSL partagé pour httpx et exécuteur de 128 threads
WHY: Cause racine mesurée trois fois : environ 37 s de load_verify_locations exécutées sur la boucle par user_scanner. Effets : boucle bloquée jusqu'à 8-10 s, sites jamais démarrés, « temps dépassé » et « Module execution timed out » en masse. Gravatar et LastPass tombent en timeout, si bien que les pivots et les confirmations sont perdus. Le pool par défaut de 20 threads affame aussi le DNS de httpx, que les appels curl_cffi occupent.
HOW: app/modules/user_scanner.py : juste après le rétablissement des __init__, créer une seule fois _SSL_CTX = httpx.create_ssl_context(). Envelopper httpx.AsyncClient.__init__ et httpx.Client.__init__ pour faire kwargs.setdefault('verify', _SSL_CTX) seulement si verify est absent ou True et si cert est absent. Le patch est global au processus, pas limité à run. Le code peut vivre dans app/core/http.py, importé par main.py. app/main.py, lifespan : loop.set_default_executor(ThreadPoolExecutor(max_workers=128, thread_name_prefix='osint')), avec shutdown(wait=False, cancel_futures=True) à l'arrêt. Créer une fixture pytest qui pose le même exécuteur pour les tests live. Adapter test_httpx_left_untouched pour qu'il vérifie le comportement (verify par défaut = contexte partagé) et non plus l'identité de __init__. Ajouter un test hors ligne de création rapide et un test de latence de boucle : une sonde asyncio.sleep(0.05) en boucle pendant user_scanner.run, sur un faux _async_worker qui crée des AsyncClient.
OK: Test hors ligne : 50 httpx.AsyncClient() créés en moins de 1 s, et deux clients partagent le même SSLContext. Sonde de latence pendant user_scanner.run sur une adresse inventée : blocage max < 1 s. Enquête complète persona.a@example.com par POST /api/search/stream : gravatar et lastpass sans « timeout », 0 « Module execution timed out », au plus 10 « temps dépassé » côté user_scanner, durée < 35 s (référence 55-58 s). test@gmail.com : au moins 60 sites trouvés par user_scanner. tests/test_user_scanner.py::test_live_fake_email_has_no_account passe 3 fois de suite.

## 2. Annuler les sous-tâches et rendre visibles les exceptions des modules et des pivots
WHY: 74 tâches user_scanner et 3 tâches wmn survivent à l'annulation du module (timeout du runner ou déconnexion du navigateur) et chargent la recherche suivante. Les exceptions des sous-modules user-scanner et des workers run_pivot (gather return_exceptions=True) disparaissent sans carte ni compteur.
HOW: Dans user_scanner.run, wmn.scan et tout module qui fait ensure_future ou gather (futurs maigret et profiles inclus) : try/finally avec for t in tasks: t.cancel(). Dans user_scanner.run, chaque tâche terminée avec une exception devient un Result exists=None, avec reason = le type de l'exception, au lieu d'être ignorée. Dans investigate(), récupérer les exceptions de run_pivot et les échecs de parse_input dans un état par pivot (ok, error et sa cause).
OK: Test hors ligne : un faux module dont 20 sous-tâches font asyncio.sleep(10) est annulé, et 0,2 s plus tard len(asyncio.all_tasks()) est revenu à sa valeur initiale. Test hors ligne : un sous-module qui lève ValueError produit une carte « inconnu » de cause ValueError. Test : un pivot dont le worker lève une exception apparaît avec status='error' dans l'événement pivots.

## 3. Tests stables (marqueur live) et banc de bout en bout sur trois cibles
WHY: La suite échoue un passage sur deux (seuil fixe « > 50 non » dépendant du réseau) et prend 96 à 130 s. Il manque aussi une mesure reproductible qui fasse foi pour « sans erreur et minimum de faux positifs » après chaque lot.
HOW: Déclarer un marqueur 'live' dans pytest.ini ou pyproject, avec addopts = -m 'not live'. L'appliquer aux tests réseau : user_scanner, crtsh, gravatar, ip_info, icons, wmn. Dans le test live user_scanner, remplacer « > 50 non » par « non ≥ 40 % des sites ayant répondu », en gardant l'assertion de 0 trouvé. Documenter dans CLAUDE.md la commande pour lancer les tests live. Créer scripts/bench.py, hors pytest. Il appelle /api/search/stream sur une adresse inventée aléatoire, beau@dentedreality.com.au et persona.a@example.com. Il sort en JSON : durée, nombres de confirmés, possibles, non trouvés et inconnus par cause, modules en timeout.
OK: `pytest -q` (hors live) passe 3 fois de suite en moins de 30 s, sans échec. `pytest -m live` passe 2 fois de suite après la tâche 1. Le banc tourne en une commande et sert de critère pour les tâches suivantes. Valeurs attendues après le lot 1 : adresse inventée, 0 trouvé ; beau@, X, GitHub et Gravatar confirmés.

## 4. Refonte de confirm() : niveaux confirmé/probable/possible, pivot fort/faible mémorisé, alias de domaines
WHY: Faille vérifiée à la ligne 101 d'investigation.py : user_scanner ou ghunt, qui n'ont pas de pseudo, « confirment » n'importe quel pseudo deviné sur le même domaine (github.com/johnsmith). Un compte Gravatar non vérifié est « confirmé (source directe) ». twitter.com et x.com ne se recoupent pas, alors que foo.github.io et bar.github.io se recoupent à tort. X et Roblox testent la disponibilité du pseudo, pas l'existence d'un profil.
HOW: tag() enregistre data['_pivot_strong'] et data['_pivot_domain']. confirm() renvoie {id: {level, reason}}, avec level ∈ {confirmé, probable, possible} et une seule définition côté serveur.

Règles :
(a) DIRECT_MODULES trouvé, avec Gravatar verified=True -> confirmé ; Gravatar verified=False -> probable.
(b) Soutien entre deux résultats de pseudo seulement si les deux pseudos sont connus et égaux (insensible à la casse).
(c) Deux sources liées à l'email, toutes deux sans pseudo, sur le même domaine (user_scanner + xposedornot/github_email) -> confirmé.
(d) Une source sans pseudo ne soutient jamais un résultat de pivot.
(e) Résultat d'un pivot fort dont _pivot_domain == result_domain -> confirmé ; un pivot fort sur un autre domaine + une deuxième source au même pseudo -> probable au maximum.
(f) Pivot faible : jamais au-dessus de possible sans ancre d'identité (tâche 12).

Ajouter ALIASES (twitter.com->x.com, bsky.social->bsky.app…) et une liste de suffixes d'hébergement partagé (github.io, blogspot.com, wordpress.com, gitlab.io, netlify.app, vercel.app) qui garde le sous-domaine. wmn : AVAILABILITY_SITES={'X','Roblox'} avec data.confidence='pseudo pris (profil non vérifié)' ; ces résultats ne peuvent pas être le seul soutien.
OK: Tests hors ligne :
- user_scanner github.com + 'wmn · johnsmith' (pivot faible) -> possible ;
- ghunt + résultat google.com d'un pivot faible -> possible ;
- Gravatar compte X beaulebens verified=True + 'wmn · beaulebens' sur x.com -> confirmé ;
- Gravatar verified=False -> probable ;
- user_scanner + xposedornot sur dropbox.com -> confirmé ;
- base_domain('twitter.com')==base_domain('x.com') ;
- foo.github.io ≠ bar.github.io.

Banc : beau@, X, GitHub et Gravatar confirmés ; adresse inventée, 0 confirmé.

## 5. Pivots : validation, n'afficher que les trouvés, relance des sources clés et état par pivot
WHY: Le slug Gravatar « beau » est relancé en pivot fort sans filtre et produit 32 possibles qui sont surtout d'autres personnes. Le pivot début d'adresse produit exactement le même bruit (environ 20 inconnus, 23 non, 0 trouvé) sur une adresse réelle et sur une adresse inventée. Quand Gravatar ou GHunt tombe, les pivots sont perdus sans signal.
HOW: Dans collect_pivots(), le preferredUsername Gravatar reste fort sur gravatar.com seulement et devient strong=False quand il est relancé ailleurs. Tous les pivots USERNAME passent la validation LOCAL_PART_RE, longueur ≥ 5 et hors GENERIC_LOCAL_PARTS, sauf les pseudos de comptes liés déclarés, qui restent forts sur leur domaine. Les 4 places sont réservées aux pivots validés. Dans investigate(), pour les résultats de vague 2, n'émettre que exists=True. L'événement 'pivots' porte, pour chaque pivot, {value, source, strong, status, counts:{found, notfound, unknown, total}}. Le détail complet reste dans l'export JSON. Pour gravatar, lastpass et ghunt : une relance sur httpx.TimeoutException ou 5xx, timeout laissé à 15 s. Si un producteur de pivots finit avec exists=None, ajouter incomplete=['gravatar'] à l'événement pivots.
OK: Test : le slug 'beau' n'est pas relancé ailleurs que sur gravatar.com ; 'beaulebens' (compte X lié) est relancé en pivot fort. Test : investigate() avec un pivot faible ne remonte aucun Result exists=None/False. Test : un gravatar simulé en timeout produit incomplete=['gravatar'] et une seule relance. Banc : persona.a@example.com, aucune carte 'wmn · persona.a' non trouvée ou inconnue et un compteur résumé présent ; beau@, au plus 10 possibles au lieu de 32, avec X, GitHub et Gravatar toujours confirmés ; adresse inventée, 0 trouvé.

## 6. Champs serveur status_detail et category sur chaque Result
WHY: Le front classe tous les exists=None en « inconnu » sans connaître la cause (app.js:41). GHunt « connexion requise » et les liens name_links sont comptés comme échecs. dns_mx, crtsh, ip_info et phone_info (exists=True) passent pour des comptes trouvés. « erreur sans détail » masque le type d'exception.
HOW: models.Result reçoit deux champs. status_detail ∈ {timeout, blocked, network, action_required, quota, error}, calculé dans runner.py (timeout du runner), dans user_scanner.convert et wmn (403, WAF, « réponse ambiguë » -> blocked ; ConnectError, ConnectTimeout, curl -> network ; timeouts -> timeout), et dans ghunt (data.action -> action_required). category ∈ {account, info, link}, dérivé de NOT_ACCOUNTS et name_links côté serveur et exposé aussi dans /api/modules. convert() remplace « erreur sans détail » par le nom de l'exception. Le niveau de confirmation de la tâche 4 est sérialisé dans chaque Result.
OK: Tests : un Result ghunt login_required a status_detail='action_required' ; un résultat dns_mx a category='info' ; name_links a category='link' ; une ConnectTimeout user_scanner a status_detail='network' et son reason contient 'ConnectTimeout'. Banc persona.a : 0 occurrence du texte « erreur sans détail ».

## 7. Interface : onglets par niveau, inconnus groupés, bannières d'action et de sources en échec, mobile
WHY: La liste « Tous » est noyée d'inconnus (176 sur 223), les comptes possibles et les infos d'infrastructure s'affichent comme « Trouvés », et l'action « connecter Google » est invisible. Sur mobile, le graphe passe avant la liste.
HOW: Fichiers app/static/app.js, index.html et style.css.
- Onglets : Confirmés (par défaut s'il y en a, sinon Possibles), Probables/Possibles, Infos, Pistes (onglet par défaut pour type=name), Non trouvés, Tous.
- Compteurs : « N confirmés · N possibles · N sans réponse » ; les liens et actions sont exclus du compteur d'inconnus.
- Inconnus : groupés dans des <details> par (module de base, status_detail), placés en bas de « Tous ».
- Barre .actions sous le résumé pour status_detail=action_required.
- Encart orange « Sources clés en échec » alimenté par pivots.incomplete, avec un bouton qui relance l'enquête complète. Pas de confirmation en JS.
- Graphe : confirmés et probables seulement par défaut, case « afficher les possibles », category=info hors du graphe.
- /api/icon seulement pour les cartes trouvées et info.
- Affichage des pivots (state.pivots) avec leurs compteurs.
- CSS sous 980 px : .list-panel{order:-1}, onglets défilables, filtre pleine largeur.
OK: Banc persona.a dans le navigateur : l'onglet par défaut ne contient aucune carte inconnue, et les inconnus tiennent en moins de 10 lignes repliées. Une recherche gmail sans connexion Google affiche la bannière « Connecter » au-dessus des résultats. dns_mx n'apparaît ni dans le graphe ni dans le compteur de comptes. Recherche par nom : 0 inconnu compté, onglet Pistes ouvert. Largeur de 375 px : pas de défilement horizontal de la page, liste avant le graphe. Aucune erreur dans la console JS.

## 8. Fiche personne en tête des résultats
WHY: Nom, lieu, entreprise, avatar, pseudos et liens clés sont dispersés dans les cartes Gravatar et GHunt, et state.pivots n'est jamais affiché. C'est la vue attendue d'un outil de recherche de personne.
HOW: index.html : <section id="profile"> entre .summary et .layout. app.js : buildProfile(results) ne retient que les résultats de niveau confirmé ou de source directe et agrège display_name/name, location, company, job_title, avatar/photo, usernames et emails. Chaque valeur est dédupliquée avec ses sources (« Beau Lebens · Gravatar, GHunt »). Une ligne « Pseudos suivis » (badge supposition si strong=false), une ligne « Liens clés » (profil Gravatar, avis Maps, agenda). Les valeurs probables sont marquées « à vérifier » et les possibles sont exclues. Section masquée si elle est vide. Pour téléphone, domaine ou IP, affichage des résultats category=info.
OK: beau@dentedreality.com.au : la fiche affiche « Beau Lebens » avec la source Gravatar et le pseudo beaulebens. Adresse inventée : fiche absente. Aucun champ ne provient d'un résultat de niveau possible (test JS ou vérification manuelle sur le banc).

## 9. Stockage SQLite unique : cache par requête, quotas, santé des sites, historique
WHY: GitHub search (10 requêtes par minute sans token) et XposedOrNot sont limités par IP du serveur, donc partagés entre tous les visiteurs. Le cache et l'historique sont prévus dans CLAUDE.md. La santé des sites (tâche 13) a besoin de la même base. Sans conception commune, on aurait deux bases séparées.
HOW: app/core/store.py avec aiosqlite ou sqlite3 dans un thread. Chemin configurable par variable d'environnement, propre à chaque instance. Tables :
- cache(module, key, value_json, expires_at) ;
- quota(name, window_start, count) ;
- site_health(module, site, consecutive_unknown, last_ok, last_try, witness_status, witness_at) ;
- history(id, query, type, started_at, duration, summary_json), sans les données de résultats sensibles des autres visiteurs.

Helpers cached(module, key, ttl) et take_quota(name, limit, per). Initialisation dans le lifespan.
OK: Tests hors ligne : la valeur en cache est relue avant le TTL et ignorée après ; take_quota refuse la 11e prise dans la minute ; la base est créée au démarrage dans le chemin configuré et y survit au redémarrage.

## 10. Sources liées à l'email : GitHub par les commits et XposedOrNot (noms de fuites seulement)
WHY: Ce sont les liens email -> identité les plus fiables disponibles sans compte. Une fuite datée est une deuxième source liée à l'email, qui permet de confirmer les résultats de user_scanner (règle (c) de la tâche 4). Les deux sources sont au plan.
HOW: app/modules/github_email.py, inputs={EMAIL}. GET api.github.com/search/commits?q=author-email:<email>&per_page=5, une seule requête par enquête, cache de 24 h, take_quota partagé. Le token du visiteur vient de sa session (Mes comptes) s'il existe. Si author.login est non nul : Result github.com, username=login, source directe et pivot fort. Sinon : Result category=info « nom déclaré dans des commits (non vérifié) », sans pivot. Quota atteint : status_detail='quota'. Ne pas utiliser /search/users.

app/modules/xposedornot.py : GET /v1/check-email/<email>, un Result info « Fuites (noms) » avec noms et dates. Une table fuite -> domaine (tirée de breach-analytics breaches_details[].domain, en lisant seulement les champs nom, domaine, date et industrie) produit des Result liés à l'email avec la raison « compte existant à la date de la fuite ». Les compilations sans domaine (Collection-1, ExploitIN…) ne créent aucun compte. Aucun champ lié aux mots de passe n'est émis.
OK: Live : torvalds@linux-foundation.org -> login torvalds, confirmé ; beau@dentedreality.com.au -> « Beau Lebens » en nom déclaré, sans pivot fort ; persona.a@example.com et adresse inventée -> 0 trouvé pour les deux modules. Test hors ligne : aucune clé contenant 'password', 'hash' ou 'plaintext' dans Result.data de xposedornot. beau@ : au moins un domaine (dropbox.com ou disqus.com) passe en confirmé grâce à la règle (c) si user_scanner le trouve. Test : 11e appel dans la minute -> status_detail='quota', pas d'exception.

## 11. Module Maigret (top 150) avec extraction de profil et garde-fous anti-faux-positifs
WHY: C'est le plus gros gain de couverture pour un pseudo (5 203 sites actifs contre 43 pour WMN), avec les données de profil (nom, lieu, liens) via socid-extractor. En revanche, les résultats sont instables d'un passage à l'autre et un faux positif est connu (Fredmiranda), d'où les garde-fous.
HOW: app/modules/maigret_mod.py, inputs={USERNAME}, timeout 45 s. Base chargée une fois avec MaigretDatabase().load_from_path(<pkg>/resources/data.json). Appel : from maigret.checking import maigret as search, avec top 150 disabled=False, timeout=8, retries=1, max_connections=30, is_parsing_enabled=True. Seuls les CLAIMED donnent une carte ; AVAILABLE et UNKNOWN sont résumés dans un seul Result. Rejet de tout CLAIMED dont url_user ne contient pas le pseudo, liste noire initiale {Fredmiranda}. ids_data est normalisé dans data (fullname, location, bio, image, links). Les liens déclarés d'un compte déjà confirmé deviennent des pivots forts ; ailleurs, ce sont de simples infos. Une analyse ciblée de Linktree s'ajoute si un tel lien apparaît. Lancement en vague 2 pour les pivots forts et pour une recherche par pseudo ; jamais pour le pivot faible du début d'adresse. Un CLAIMED maigret ne soutient un WMN que si les pseudos sont égaux, et ne fait pas dépasser « possible » à un pivot faible. Module maigret_all désactivé par défaut. try/finally d'annulation (tâche 2).
OK: Pseudo inventé (14 caractères aléatoires) : 0 carte trouvée. beaulebens : au moins 10 CLAIMED, dont Keybase ou GitHub avec fullname='Beau Lebens' ou un lieu dans data. Durée du module < 40 s. Sonde de latence de boucle pendant maigret : max < 1 s. Recherche par pseudo complète : aucune carte UNKNOWN individuelle de maigret.

## 12. Ancres d'identité : preuves Keybase, profils GitHub, empreinte d'avatar et état « conflit »
WHY: Que deux sources donnent le même pseudo prouve qu'un compte existe, pas qu'il appartient à la cible. Les preuves Keybase (cryptographiques) et le hash Gravatar de l'avatar lient un compte à la personne quasiment sans faux positif. Un nom complet différent de l'ancre écarte les homonymes de pseudo.
HOW: app/modules/profiles.py, version 1 réduite à deux API. Keybase user/lookup.json : les preuves twitter, github et site deviennent des Pivot(strong=True, domain), et le compte prouvé passe en « confirmé (preuve Keybase) ». GitHub /users/<login> : name, blog, location, twitter_username déclaré. Appelé seulement pour les comptes déjà trouvés ou les pivots forts, au plus 6 par enquête, avec cache.

Dans confirm() :
- extraire /avatar/([0-9a-f]{32}|[0-9a-f]{64}) de data.avatar, data.image et data.gravatar_url, en excluant les avatars par défaut ;
- hash égal à md5 ou sha256 de l'email cherché -> confirmé (même email) ;
- hash partagé entre deux comptes sans correspondance avec l'email -> ces deux comptes seulement sont liés ;
- ancres = noms des sources directes et confirmées ;
- profil dont le nom complet normalisé (au moins 2 mots, sans accents) diffère de l'ancre -> level 'conflit', jamais confirmé ;
- concordance de nom -> probable au maximum.

Logique propre à PANDITE, sans import de user_scanner.core.confidence.
OK: Tests hors ligne :
- un profil dont l'avatar a le hash md5 de l'email cherché est confirmé ;
- un profil nommé « Jean Martin » alors que l'ancre est « Beau Lebens » passe en conflit ;
- même nom sans autre preuve -> probable ;
- avatar par défaut ignoré.

Live : beaulebens, Keybase renvoie des preuves twitter et github qui confirment X et GitHub ; pseudo inventé -> 0 appel de profil.

## 13. Santé des sites : sauter les sites toujours cassés et témoin négatif sur les sites qui disent « trouvé »
WHY: Environ 75 inconnus reviennent à l'identique d'une recherche à l'autre (Alza 403, Etsy WAF, sites en ConnectError) et rallongent les recherches de 10 à 15 s. Aucun mécanisme ne détecte un site qui répond « trouvé » pour n'importe quoi (signature périmée), alors que c'est la source principale de faux positifs.
HOW: app/core/health.py, sur la table site_health (tâche 9), pour user_scanner, wmn et maigret. Après 3 inconnus consécutifs sur au moins 2 recherches distinctes, le site est sauté pendant 24 h, avec un seul essai de contrôle par jour, et réactivé dès qu'il répond oui ou non. Les sites sautés sont listés sur une ligne « N sites non vérifiables depuis ce serveur ». Témoin négatif, en tâche de fond, au plus une fois par 24 h et par site, seulement pour les sites qui viennent de répondre « trouvé » : pseudo aléatoire de 14 caractères, ou email aléatoire sur un domaine inexistant réservé (example.invalid ou un domaine contrôlé, pas @gmail.com). Si le témoin répond trouvé, le site est marqué non fiable et ses trouvés sont rétrogradés en possible, avec la raison « site non fiable ». Pas de balayage complet au démarrage.
OK: Test hors ligne : un site factice qui répond toujours « trouvé » est marqué non fiable après un témoin, et ses résultats passent en possible. Un site factice inconnu 3 fois sur 2 recherches est sauté, puis réactivé après une réponse « non ». Banc persona.a à la 3e exécution : au plus 25 inconnus au total et durée réduite d'au moins 5 s par rapport à la 1re exécution. Adresse inventée : 0 trouvé.

## 14. Réglages mesurés : règle de collision des pseudos, pivots lancés plus tôt, délais, Dockerfile
WHY: Ces réglages ne valent qu'avec les correctifs précédents et une mesure proche de la prod. Le réseau de dev Windows (WinError 10054, connexions de 11 s) et le coût de load_verify_locations, propre à la version d'OpenSSL et de Python, faussent les constantes.
HOW: Écrire un Dockerfile Debian avec Python 3.13, les deux venvs et GHunt, et y lancer scripts/bench.py comme référence. Règle de collision : après la vague 2, un pivot trouvé sur au moins X % des sites vérifiables (X calibré sur beaulebens, beau et un pseudo inventé, via WMN et maigret) devient « pseudo courant » : ses résultats passent en possible et sont repliés, sauf sur son domaine d'origine. Lancer les pivots forts dès la fin de gravatar et ghunt, sans attendre user_scanner (variante simple, sans file dynamique). Ensuite seulement, d'après les mesures : CONCURRENCY 40 -> 100, DEADLINE 45 -> 30, REQUEST_TIMEOUT de WMN inchangé sauf si la mesure en prod montre un gain sans perte.
OK: La recherche 'beau' en relance de pivot est classée pseudo courant, alors que beaulebens ne l'est pas. Banc dans le conteneur : persona.a durée < 25 s, au plus 10 inconnus dus à un timeout ; beau@, X, GitHub et Gravatar confirmés ; adresse inventée, 0 confirmé et 0 possible. Le nombre de « non » de user_scanner ne baisse pas de plus de 5 % par rapport à la configuration précédente.

## 15. Compléments : export lisible, recherche par nom, RDAP
WHY: Rapport utilisable pour les TP et les CTF ; vraie recherche pour l'entrée nom + prénom (aujourd'hui de simples liens) ; RDAP prévu au plan pour les domaines personnels.
HOW: Export : JSON nettoyé (sans les clés _, avec un bloc summary par niveau), @media print qui cache le graphe et les onglets, puis un rapport .md côté client (cible, date, durée, fiche, confirmés avec leur preuve, possibles, pivots, sources en échec groupées, mention d'usage légal). app/modules/name_search.py : GitHub search/users q=fullname:"…" et Bluesky searchActors. Seuls sont gardés les résultats dont le nom normalisé contient le prénom ET le nom, en category=link (candidats) avec un bouton « relancer ce pseudo » ; jamais comptés comme comptes ni confirmés ; quota GitHub partagé (tâche 9). app/modules/rdap.py (domaine et IP) via rdap.org, timeout 12 s, repli « injoignable depuis ce réseau ».
OK: Export JSON : aucune clé commençant par _ et un bloc summary présent. Aperçu d'impression : le graphe n'est pas visible. « Beau Lebens » -> beaulebens dans les candidats, aucun candidat compté dans les compteurs de comptes. Nom inventé -> 0 candidat. RDAP wikipedia.fr -> registrar et dates en moins de 12 s. Test hors ligne : un ConnectError RDAP donne status_detail='network' et non une exception.

REJECTED:
- fiab-1 (variante thread et boucle dédiés à user_scanner) : inutile une fois la boucle débloquée par perf-1, et plus risqué. Patch SSL limité à la durée de run écarté : il crée une course avec les modules concurrents.
- fiab-8 (timeouts à 25 s) : après perf-1, Gravatar et LastPass répondent en environ 1,2 s. On garde 15 s et une relance.
- ux-4 (reconfirmation côté client après une relance ciblée) : elle dupliquerait confirm() en JS. Le bouton relance l'enquête complète.
- noise-2 (exiger confidence='haute' pour un pivot faible) : redondant, le résultat reste « possible » de toute façon.
- fiab-6 (balayage témoin complet au démarrage et estimation « < 0,5 % ») : trop de requêtes, et le chiffre n'est pas mesuré.
- cov-1 (maigret « source indépendante » qui confirme un pseudo deviné) : la concordance WMN + maigret prouve l'existence du compte, pas son propriétaire.
- cov-3 (même nom complet sur 2 plateformes = confirmé) : les homonymes existent, donc probable au maximum.
- cov-4 (une fuite qui confirme un résultat de pivot pseudo) : elle ne soutient que les résultats liés à l'email.
- cov-6 (b) (socid extract sur le HTML brut de tous les comptes WMN) : {} mesuré sur GitHub et Keybase. Seul le ciblage Linktree est retenu.
- cov-8 (autres emails de la clé PGP en pivots automatiques) : les UID ne sont pas vérifiés.
- ux-9 : effort L pour un gain surtout visuel ; l'essentiel (possibles masqués dans le graphe) est dans la tâche 7.

LATER:
- ux-9 graphe à deux niveaux par pivot (r.via) : à reprendre une fois les niveaux de confiance stabilisés.
- cov-8 clé PGP via keyserver.ubuntu.com : simple info « nom déclaré », valeur faible.
- cov-9 Wayback CDX : pour l'instant, au plus un lien vers les archives sans requête ; le first_seen viendra pour les comptes confirmés (au plus 8, en tâche non bloquante).
- cov-3 suite (Bluesky, Mastodon, GitLab, Docker Hub, HN) : seulement si les ids_data de Maigret ne les couvrent pas.
- cov-10 InternetDB Shodan et crt.sh (timeout 20 s + relance) : injoignables depuis le réseau de dev, à activer après un test depuis le conteneur Debian.
- Modules à clé (VirusTotal, AbuseIPDB, GreyNoise) et SearXNG + onglet Dorks avancé : après le socle fiabilité/UI, avec status_detail='action_required' pour une clé manquante.
- ux-10 rendu incrémental et événements de progression de user_scanner : peu utiles une fois les inconnus groupés ; seul le chargement des logos limité aux trouvés est déjà dans la tâche 7.
- GHunt Google Maps (endpoint 400 côté Google) : on garde les liens tant que Google ne rétablit pas l'endpoint, rien à corriger chez nous.

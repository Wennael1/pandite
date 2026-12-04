# Plan 2 — pseudo, téléphone, domaine/IP, nom (débat multi-agents du 2026-11-30)

## Diagnostics des experts

### pseudo
Mesures faites ce jour avec de vraies requêtes, scripts dans un dossier temporaire hors projet. Aucun fichier du projet n'a été modifié.

Point de départ (scripts.eval_tp) : oldnick42 0/8 et nickc99 0/5, en 21 à 27 s.

Le propriétaire a raison : TikTok @newnick42 existe (oEmbed 200). Découverte clé : la Wayback Machine (CDX par préfixe tiktok.com/@oldnick42*, 0,7 s) archive une vidéo de @oldnick42 dont la page contient uniqueId=newnick42. Le compte a donc été RENOMMÉ, et le renommage se détecte sans deviner de variante.

Autres preuves mesurées :
- la capture Wayback du Reddit supprimé Xx_EXEMPLE99_xX contient « persona.b[at]example.com », l'email attendu, qu'il faut réinjecter dans le parcours email ;
- l'avatar (dHash avec Pillow) relie X, TikTok nickb_1 et SoundCloud NickB à 0 ou 1/64, contre 32 à 40/64 pour des comptes sans lien ;
- Maigret en top 150 prend 32 s et donne 0 faux positif sur un pseudo inventé. Il extrait le nom affiché NickB, qui mène à SoundCloud (Jean Exemple) ;
- en top 500, Fredmiranda répond « trouvé » sur tous les pseudos, y compris inventés : liste noire nécessaire ;
- 85 variantes de oldnick42 donnent 3 comptes TikTok existants, dont 2 homonymes : une variante n'est montrée que si l'avatar ou la Wayback la corroborent ;
- Reddit renvoie 403 sur toutes les URL, même pour spez, depuis ce réseau ;
- fxtwitter fonctionne de nouveau, ce qui contredit CLAUDE.md ;
- 9GAG reste inaccessible : httpx échoue (ConnectError) et Maigret le désactive. Le test d'imitation de l'empreinte TLS (curl_cffi) a été refusé par les permissions de la session, et je ne l'ai pas contourné : c'est au propriétaire de décider.
- Trello archivé n'est que du JS, et le tableau est introuvable en direct (404).

Ordre conseillé : P1 Wayback, P2 lecture des bios et pivots email, P3 Maigret, P4 avatars, P5 règles de confirmation propres au pseudo, puis P6 à P10.

Rappel estimé à partir des mesures, pas encore implémenté : oldnick42 1/8 en automatique (4/8 depuis nickb_1) ; nickc99 0/5 sans 9GAG.

### telephone
Entrée TÉLÉPHONE, avec tous les tests faits en vrai le 2026-11-30 et aucun fichier du projet modifié (scripts et fichiers téléchargés dans le scratchpad). Constat principal : phone_info s'appuie sur la bibliothèque phonenumbers, qui se trompe d'opérateur et valide des numéros jamais attribués. Sur 2 431 numéros 06/07 tirés au hasard et jugés « valides » par phonenumbers, 398 (16 %) ne figurent dans aucune tranche attribuée par l'ARCEP. 0644660000 (tranche Onoff) est donné comme « Transatel » et 0755535000 (tranche Twilio) comme « Legos ». Le fichier public de l'ARCEP (MAJNUM.csv, sans clé, mis à jour) corrige les deux défauts et repère les numéros virtuels ou jetables. Le seul vrai pivot téléphone -> pseudo/nom, légal et sans prévenir la cible, est la méthode Telegram contacts.resolvePhone avec le compte du visiteur. Je l'ai vérifiée dans la documentation, mais je n'ai pas pu la tester (pas de clé). La recherche web marche (DuckDuckGo HTML répond 200), mais elle produit des faux positifs sans filtre : le numéro fictif 06 12 34 56 78 renvoie « Jinri à Cassis » sur des annuaires inversés générés pour tous les numéros. Pas faisable aujourd'hui, mesuré : WhatsApp (la page wa.me ne dit pas si le numéro a un compte), t.me/+numéro (même page « Join group chat on Telegram » pour tous les numéros), Pages Jaunes en requête automatique (403 pour les robots), portabilité (pas de données publiques). Signal, Truecaller, ignorant et les parcours « mot de passe oublié » sont exclus pour des raisons légales ou de faux positifs. Le numéro ne rend jamais un compte « confirmé » à lui seul : il sert d'ancre quand la même valeur E.164 apparaît dans deux sources indépendantes.

### domaine
Mesures faites le 2026-11-30 depuis le réseau de dev, avec le httpx du venv. Les scripts sont dans un dossier temporaire hors projet (t1 à t8.py). Aucun fichier du projet n'a été modifié.

Point de départ : une recherche de troyhunt.com sur le serveur actuel ne donne que le DNS. ip_info finit en timeout parce qu'une seule IP sur 4 a échoué (ConnectTimeout), et crtsh finit en erreur réseau après 21 s (ConnectError), alors que curl obtient la réponse en 24 s. Aucun pivot n'est produit, la fiche est vide.

Constat d'architecture : collect_pivots() (investigation.py) ne garde que les pivots USERNAME et ne relance que les modules de pseudo. Un email trouvé sur un domaine ne peut donc pas repasser par le parcours email, qui est la référence de qualité. C'est le premier verrou à lever.

Sources testées pour de vrai :
- **Fonctionnent** : RDAP rdap.org pour le domaine (0,2 à 0,5 s) et le RDAP du registrar en 2e saut (lien rel=related) ; RDAP IP (ARIN, RIPE) ; WHOIS port 43 en repli (.au en 1,1 s) ; security.txt, /contact, page d'accueil (emails, rel=me, liens sociaux, meta author) ; Keybase lookup?domain= ; vérification rel=me de Mastodon (verified_at) ; Bluesky _atproto ; Gravatar des emails trouvés ; Wayback CDX (12 s) et available (9 s) ; certspotter (1,1 s) ; HackerTarget hostsearch (quota de quelques dizaines par jour) ; RIPEstat ; ipinfo.io.
- **Bloquées** : InternetDB (réseau de dev : RST en https, page « Web Page Blocked » en http, même avec curl_cffi) ; RDAP .au (RST) ; OTX passive DNS (429, authentification requise) ; korben.info renvoie 403 à httpx mais répond normalement à curl_cffi impersonate=chrome ; la recherche GitHub « in:blog » ne trouve rien (abandonnée).

Principe de confiance proposé : l'adresse du domaine est un fait certain. Un compte n'est confirmé que par un lien déclaré dans les deux sens (Mastodon verified_at, Bluesky _atproto, preuve Keybase), par le registre en clair, ou par la page du site lui-même pour un lien sortant. Restent toujours de simple contexte, jamais des preuves sur la personne : l'IP, l'ASN, la géolocalisation, le CDN et le reverse IP.

### nom
Entrée NOM + PRÉNOM, mesures réelles du 2026-11-30, scripts (names.py et names2.py) dans un dossier temporaire hors projet. Aucun fichier du projet n'a été modifié.

Six sources répondent sans compte et en moins de 1 s chacune, toutes en JSON : GitHub search/users avec fullname:, Bluesky searchActors, Mastodon v2/search, Keybase user_search, l'API Recherche d'entreprises (dirigeants) et Wikidata. StackExchange, ORCID et Wikipedia répondent aussi, mais plus lentement ou de façon irrégulière : StackExchange a mis 1 à 21 s, avec un ConnectTimeout. Écartées : GitLab (injoignable, HTTP 000), Codeberg (0 résultat même pour Torvalds, 4-5 s), HN Algolia (compte des mentions, pas des personnes). SearXNG n'a pas pu être testé : pas de docker sur le poste. La fiche 17 reste ouverte, sans preuve.

Les homonymes sont le vrai sujet :
- GitHub renvoie 5 comptes nommés exactement « Linus Torvalds », dont 4 imposteurs.
- « Jean Dupont » donne 25 dirigeants rien que sur la 1re page de 25 entreprises, plus 5 comptes Bluesky.
- Bluesky renvoie 24 résultats sans rapport pour « Jean Exemple ». Le filtre strict sur les mots les ramène à 0.
- Un nom inventé donne 0 partout.

Le nom seul ne doit donc jamais produire de « confirmé ». Seuls deux éléments font monter un candidat :
- une déclaration croisée : Wikidata P2037/P4033 désigne exactement les comptes torvalds et torvalds@social.kernel.org trouvés par GitHub et Mastodon ;
- un recoupement avec le parcours pseudo/email : le profil SoundCloud nickb_1 affiche full_name « Jean Exemple », le nom de la persona de TP.

Pour les cas de TP, l'entrée nom ne retrouve rien seule : « Jean Exemple » et « Paul Exemple » donnent 0 partout. Sa valeur est double : servir de critère de correspondance dans les autres parcours, et produire des pseudos à relancer. Exemple : personab relancé donne 3 comptes WhatsMyName (SoundCloud, X, YouTube), encore à vérifier.

Restitution proposée : une liste de candidats classés par score, avec les critères remplis affichés en pastilles et des boutons « relancer ce pseudo/email ». Les liens actuels sont gardés dans un onglet « À ouvrir ».

## Arbitrage
Plan d'arbitre, 14 tâches. J'ai relu le code pour vérifier le verrou commun. Dans app/core/investigation.py, collect_pivots ne garde que InputType.USERNAME (l.100) et la vague 2 n'appelle que modules_for(USERNAME) (l.219). La règle (e), qui donne « confirmé » quand le domaine du pivot fort est celui du résultat, est déjà dans confirm(). Les fiches docs/tasks/00 et 11 à 18 existent.

L'ordre suit trois principes.
1) Le socle commun passe d'abord, dans cet ordre : banc de mesure avec témoins inventés, puis refactor UNIQUE de confirm() (P5, D10, N4 et TEL-08 touchent tous cette fonction : jamais en parallèle), puis profile_text et la vague EMAIL (P2 et D1 sont la même modification), puis client Wayback partagé et budget de temps.
2) Ensuite viennent les tâches à fort impact mesuré sur les cas de TP. Le renommage Wayback oldnick42 -> newnick42 est prouvé sans devinette : il répond directement au retour de l'utilisateur, qui confirme que @newnick42 existe. Viennent ensuite les lecteurs de profil fusionnés (P6 et N6), les avatars et Maigret.
3) Enfin, chaque autre entrée reçoit une version utile et sans faux positif : téléphone (ARCEP), domaine (robustesse, RDAP, site_contacts, preuves croisées) et nom (candidats filtrés et plafonnés).

Amendements des sceptiques intégrés :
- fxtwitter sert de lecteur best-effort seulement. Un 404 ou un 403 donne « inconnu », jamais « absent ». C'est vérifié par le sceptique : 404 sur des comptes existants.
- Le CDX est mesuré à 20,6 s et non 0,7 s. Il ne bloque jamais : ses résultats arrivent en retard.
- curl_cffi impersonate est retiré partout, y compris dans le repli de D2 : c'est un contournement.
- TEL-02 passe exclusivement par SearXNG.
- TEL-05 devient un simple lien.
- ORCID est fusionné dans N1.
- tp_cases.json est commité (95992c7) : les nouveaux cas vont dans un fichier séparé pour ne pas toucher au fichier du propriétaire.

Les propositions rejetées pour un motif factuel restent dehors, faute de vérification. TEL-03 n'a pas été testé ; N10 et D9 ne sont pas mesurables depuis ce réseau.

Critère transversal pour chaque tâche : pytest -q vert, scripts.bench sur un email de référence à ±10 % de durée et sans régression des confirmés, scripts.eval_tp lancé avant et après, un commit par tâche.

## 1. [commun] Banc de mesure : reprises intermédiaires, témoins inventés, cas domaine, garde-fou URL
**Pourquoi** : Sans mesure par étape ni témoin négatif, on ne peut pas prouver qu'une tâche apporte du rappel sans faux positifs. La chaîne coupée en amont (9GAG, commentaire TikTok) masque aujourd'hui tout progrès : oldnick42 0/8, nickc99 0/5.

**Comment** : Nouveau fichier tests/fixtures/tp_stages.json, sans modifier tp_cases.json. Il contient :
- les starts intermédiaires nickb_1, NickB et Xx_EXEMPLE99_xX avec leurs attendus ;
- 2 pseudos inventés aléatoires (attendu [] et 0 confirmé ou probable) ;
- domain_cases : troyhunt.com, jvns.ca, example.com, un domaine inventé .invalid et wikipedia.fr (organisation) ;
- les témoins +33612345678 (fictif) et nom inventé « Zorbak Quilmendre ».
Trello, BNB, Mastodon hosnet, l'avis Google Maps et le commentaire TikTok sont marqués « hors portée automatique » et exclus du dénominateur.
scripts/eval_tp.py lit les deux fichiers et affiche par cas : trouvé par étape (vague 1, pivots, Wayback, avatar), extra_confirmed/extra_possible par module, durée. Code de sortie non nul si un témoin inventé produit un résultat confirmé ou probable. Les entrées pas encore gérées sont indiquées « non applicable ».
Ajout de tests/test_guardrails.py (hors ligne) : il parcourt toutes les URL littérales des app/modules/*.py et échoue sur un segment de chemin reset, recover, forgot, otp, send-sms ou password. Il ne déclenche pas sur 'verified'.
Section « Téléphone : exclu, et pourquoi » dans CLAUDE.md (TEL-07) : WhatsApp, Signal, parcours de récupération et SMS, ignorant, Truecaller/Sync.me/GetContact, HLR et portabilité payants.

**Acceptation** : python -m scripts.eval_tp affiche les rappels par étape pour tous les cas, dans un temps inférieur ou égal à 10 min. Les 2 pseudos inventés donnent 0 confirmé et 0 probable (sortie 0 aujourd'hui). Le test garde-fou est vert sur le code actuel et rouge sur un module factice contenant /forgot-password. pytest -q est vert. tp_cases.json n'est pas modifié (git diff vide).

## 2. [commun] Refactor de confirm() en table de règles par origine, et règles de la recherche par pseudo
**Pourquoi** : P5, D10, N4 et TEL-08 modifient tous confirm(). Sans refactor préalable, on aura des conflits et des règles divergentes. Pour un pseudo de départ, rien ne permet aujourd'hui de monter en « confirmé » sur une preuve de lien, ni d'empêcher les devinettes de monter.

**Comment** : Dans app/core/investigation.py, transformer confirm() en liste ordonnée de règles (fonction, niveau, raison, origines concernées), avec la docstring à jour. Les règles email existantes ne changent pas : leurs tests restent identiques.
Nouvelles règles « preuve de lien » (les données arrivent dans les tâches suivantes), testées sur des Result synthétiques :
- (h) data.renamed_from = pseudo de départ (source Wayback) donne « confirmé » ;
- (g) data.same_avatar_as contenant un compte confirmé ou l'ancre donne « confirmé » ; même avatar entre deux comptes non ancrés donne « probable » au maximum ;
- (i) pseudo, email ou lien déclaré dans la bio d'un compte confirmé et retrouvé sur la plateforme indiquée donne « confirmé » ;
- même numéro E.164 dans deux sources indépendantes : même rang que l'avatar.
Plafonds :
- pivot faible, variante, nom affiché ou candidat nom (kind=name_candidate) : « possible » au mieux sans preuve de lien ;
- source instable (fxtwitter) : jamais une preuve suffisante ;
- site en liste noire ou « disponibilité seule » : jamais au-dessus de « possible » ;
- category info ou link : jamais compté.
L'événement confirm compte les preuves par type.

**Acceptation** : Un test par règle et par plafond (au moins 12 tests), plus un test « pseudo inventé, Result synthétiques bruités : 0 confirmé ». scripts.bench sur l'email de référence donne exactement les mêmes niveaux qu'avant (diff vide sur la colonne niveau). eval_tp ne varie pas. pytest -q est vert.

## 3. [commun] profile_text.py et vague EMAIL depuis les pivots forts, pour toutes les entrées
**Pourquoi** : Le parcours email, jugé bon, ne reçoit jamais les emails trouvés ailleurs (collect_pivots l.100 et vague 2 l.219 réservés à USERNAME). C'est le seul chemin automatique vers persona.b@example.com (bio Reddit archivée) et vers domaine -> email -> Gravatar (troy@troyhunt.com -> troyhunt).

**Comment** : Nouveau fichier app/core/profile_text.py, avec des fonctions pures testées hors ligne :
- extract_emails : formes [at], (at), « at », [dot] ; identifiants fédivers @u@instance exclus ;
- extract_aka : motifs AKA, aka, alias, a.k.a. ;
- extract_handles ;
- extract_profile_links : URL de profil -> (plateforme, pseudo), en ignorant les liens de partage ;
- extract_phones : PhoneNumberMatcher leniency=VALID, avec exclusion des numéros d'exemple.
Dans investigation.py :
- collect_pivots accepte les Pivot(EMAIL) seulement si strong=True. Une adresse devinée n'est jamais acceptée.
- Sont exclues les adresses de rôle (abuse@, noc@, hostmaster@, postmaster@, privacy@) et les relais (contact.gandi.net, domain-contact.org, whoisprivacy, withheldforprivacy).
- 2 emails au plus, en plus des 4 pseudos de MAX_PIVOTS, et 2 sauts au maximum.
- La vague email relance modules_for(EMAIL) sauf dns_mx et crtsh. GHunt reste limité aux comptes de TP. tag() pose _pivot_type='email'.
- Une source directe sur un email pivot donne au mieux « probable » (raison « email publié sur X »), sauf si une règle de lien de la tâche 2 s'applique.
- Un nom affiché n'est relancé comme pseudo faible que s'il ressemble à un handle (sans espace).

**Acceptation** : Tests hors ligne :
- 'Business inquiries : persona.b[at]example.com' donne l'email ;
- 'AKA Xx_EXEMPLE99_xX' donne un pivot fort ;
- un Pivot EMAIL faible n'est jamais relancé ;
- abuse@ et *@domain-contact.org sont filtrés ;
- sebsauvage@framapiaf.org n'est pas un email.
Test live (-m live) : un Result synthétique portant troy@troyhunt.com en pivot fort donne Gravatar troyhunt. Les témoins inventés d'eval_tp donnent toujours 0. Le bench email ne change pas (±10 % de durée).

## 4. [pseudo] Client Wayback partagé, module wayback pour le pseudo (renommages, comptes supprimés), Reddit « bloqué », résultats tardifs
**Pourquoi** : C'est la seule voie mesurée qui retrouve @newnick42 sans deviner : la capture TikTok de @oldnick42 contient uniqueId=newnick42. Elle donne aussi Reddit Xx_EXEMPLE99_xX supprimé et nickb_1 sur Reddit, bloqué en direct (403). Le CDX prend jusqu'à 20-40 s : il faut un budget global et des résultats tardifs.

**Comment** : Nouveau fichier app/core/wayback.py : cdx() et snapshot(id_). Sémaphore global 4, timeout 30 s avec 1 relance, cache SQLite de 7 jours et quota dans store.py. Un timeout donne « inconnu », jamais « absent ». Seuls les statuts 200 sont retenus.
Nouveau module app/modules/wayback.py (USERNAME, lancé aussi sur les pivots forts). Gabarits tiktok.com/@{u}*, reddit.com/user/{u}*, x.com/{u}*, instagram.com/{u}*, 9gag.com/u/{u}*, trello.com/{u}*, avec collapse=urlkey et limit=20.
TikTok : lire 1 ou 2 captures et extraire uniqueId, nickname, signature et avatarLarger. Si uniqueId diffère du pseudo et que l'oEmbed live du uniqueId répond 200 : Pivot(USERNAME, uniqueId, strong=True, domain=tiktok.com) et data.renamed_from.
Résultat : category=account, data.archived=True, snapshot_url, libellé « existait le JJ/MM/AAAA ». La bio et l'avatar de la capture passent dans profile_text.
Dans wmn.py et status.py : un 403 Reddit reconnu par un marqueur HTML stable (pas par la taille) donne status_detail=blocked.
Dans le runner, budget de temps global par recherche. Les tâches longues sont publiées en flux comme résultats tardifs, avec l'état « en cours » ou « incomplet » dans app.js. La fin de la vague 1 n'attend pas Wayback.

**Acceptation** : Test hors ligne sur la capture TikTok enregistrée : pivot fort newnick42 avec domain=tiktok.com. eval_tp :
- oldnick42 : newnick42 (TikTok) passe en confirmé, rappel au moins 1/8 (0 aujourd'hui) ;
- start Xx_EXEMPLE99_xX : Reddit archivé trouvé et persona.b@example.com en pivot email, via la tâche 3 ;
- start nickb_1 : Reddit archivé trouvé ;
- pseudos inventés : 0 résultat Wayback, 0 confirmé.
Premiers résultats d'une recherche pseudo en 30 s ou moins comme aujourd'hui, total 90 s ou moins, et état « incomplet » affiché si le CDX expire. Le bench email ne change pas.

## 5. [pseudo] Lecteurs de profil normalisés (TikTok, SoundCloud, X best-effort, GitHub, Bluesky)
**Pourquoi** : WhatsMyName ne dit que « existe ». Les avatars (tâche 6), les bios et le nom affiché viennent des profils. SoundCloud NickB donne full_name=Jean Exemple, le nom de la persona, et TikTok nickb_1 donne nickname NickB.

**Comment** : Un fichier par site sous app/modules/ (profile_tiktok, profile_soundcloud, profile_x, profile_github, profile_bluesky), avec une sortie normalisée data={username, fullname, bio, image, links, location}. Ils sont lancés SEULEMENT sur les plateformes où un compte a déjà été trouvé (vague 2 bis).
- TikTok : JSON intégré (statusCode 0 = présent, 10221 = absent) et oEmbed author_name.
- SoundCloud : JSON d'hydratation (full_name, avatar_url passé de -large à -t500x500, city).
- X : api.fxtwitter.com, 1 relance. Un 404 ou un 403 donne « inconnu », source marquée instable.
- GitHub API et Bluesky getProfile.
Le texte passe par profile_text (tâche 3), et les AKA, liens et emails déclarés deviennent des pivots forts. Le nom affiché va dans la fiche personne et est comparé, via name_match (app/core/names.py, créé ici en version minimale), au nom recherché ou au contexte. Ce critère ne confirme jamais seul.
Mettre à jour CLAUDE.md : fxtwitter est un lecteur instable, jamais une preuve d'absence.

**Acceptation** : Tests hors ligne sur les HTML et JSON enregistrés (TikTok newnick42, SoundCloud NickB, fxtwitter nickb_1). eval_tp start nickb_1 : TikTok et X avec image, fiche personne affichant « Jean Exemple ». Pseudos inventés : 0 lecture lancée, puisqu'aucun compte n'a été trouvé. Le surcoût d'une recherche pseudo est de 8 s ou moins. Aucun « absent » ne provient de fxtwitter (test).

## 6. [pseudo] Comparaison d'avatars dHash (fiche 12) comme preuve de lien
**Pourquoi** : Dans le cas oldnick42, le lien entre TikTok/X nickb_1 et SoundCloud NickB repose sur le même avatar. La séparation mesurée est nette : 0-1/64 pour un même avatar, 32-40/64 pour des avatars différents.

**Comment** : Nouveau fichier app/core/avatars.py : téléchargement plafonné à 2 Mo, dHash 64 bits avec Pillow (déjà installé, aucune dépendance), cache SQLite par URL.
Passe d'enquête après la tâche 5 : comparer tous les comptes qui ont data.image, avec un seuil de distance de 4 ou moins.
Exclusion des avatars par défaut ou génériques : hash servi pour un pseudo inventé, ou commun à 3 pseudos sans lien ou plus (liste calibrée en live et stockée).
Le résultat data.same_avatar_as alimente la règle (g) de la tâche 2. app.js affiche les vignettes côte à côte dans la fiche personne. Rattacher à docs/tasks/12.

**Acceptation** : Tests hors ligne : paires enregistrées à une distance de 1 ou moins, non-paires à 30 ou plus, avatar par défaut exclu. eval_tp start nickb_1 : TikTok, X et SoundCloud NickB reliés, au moins 3/8 attendus trouvés dont au moins 2 confirmés. Pseudos inventés : 0 lien d'avatar. Le passage prend 5 s ou moins pour 10 avatars.

## 7. [pseudo] Maigret top 150 en bibliothèque (fiche 11), avec liste noire apprise sur pseudo inventé
**Pourquoi** : En mode simple, seul WhatsMyName tourne, sur 43 sites et sans données de profil. Maigret top 150 a été mesuré à 0 CLAIMED sur un pseudo inventé en 32 s, et il fournit fullname, bio et image.

**Comment** : Nouveau fichier app/modules/maigret_mod.py :
- maigret.checking.maigret(timeout=8, max_connections=30, retries=1, is_parsing_enabled=True), top=150 et 500 en mode avancé ;
- lancé EN PARALLÈLE de wmn dans la vague 1 ;
- liste noire de départ {Fredmiranda, Coderwall, FilmWeb, RubyGems}, enrichie par site_health de store.py grâce à un test périodique sur un pseudo inventé (pas à chaque recherche) ;
- un CLAIMED est rejeté si url_user ne contient pas le pseudo ;
- une carte par CLAIMED, et un seul résumé pour les UNKNOWN et AVAILABLE ;
- socid alimente data.fullname, bio et image pour les tâches 5 et 6.
Un CLAIMED seul donne « possible ». Avec wmn sur le même domaine, il donne « probable » (règle b). « Confirmé » exige une preuve de lien.

**Acceptation** : Banc : pseudo inventé = 0 CLAIMED retenu (obligatoire avant activation). nickb_1 donne X et TikTok avec image. La durée de la recherche pseudo augmente de 15 s ou moins (parallèle), avec un total de 90 s ou moins. Le nombre de possibles sur nickc99 n'augmente pas de plus de 10 (fiche 00). Les témoins d'eval_tp restent à 0.

## 8. [pseudo] Liens à ouvrir et champ « coller un texte trouvé » (9GAG, commentaires, avis)
**Pourquoi** : 9GAG coupe les clients non-navigateur. Imiter l'empreinte TLS serait un contournement : c'est refusé. Les sources manuelles du TP (bio 9GAG, commentaire TikTok, avis Google Maps) doivent pouvoir réalimenter la chaîne.

**Comment** : Pour une entrée pseudo, ajouter des liens category=link (9gag.com/u/{u}, recherche du pseudo sur les moteurs). Dans app.js, un champ « Coller un texte trouvé » sur chaque lien. Il appelle un endpoint qui passe le texte dans profile_text et relance les pivots extraits, marqués source=utilisateur, sur les vagues pseudo et email.
La décision « pas de curl_cffi impersonate » est consignée dans CLAUDE.md : aucun module ne l'utilise.

**Acceptation** : Test hors ligne : coller 'AKA Xx_EXEMPLE99_xX' relance le pseudo. Test live via eval_tp : avec un texte collé simulé, nickc99 donne Reddit archivé et persona.b@example.com, soit au moins 2/5 attendus (0 aujourd'hui). Aucune requête vers 9gag.com n'est faite par l'outil (test). grep impersonate dans app/ ne renvoie rien.

## 9. [telephone] Téléphone : attribution ARCEP, liens à ouvrir et bloc « Numéro »
**Pourquoi** : phonenumbers déclare valides des numéros jamais attribués (398 sur 2 431 mesurés) et donne un opérateur faux pour les MVNO (0644660000 = Onoff, pas Transatel). Il n'y a aujourd'hui qu'un seul résultat brut, sans fiche.

**Comment** : Nouveau fichier app/modules/phone_arcep.py (FR et DOM) : MAJNUM.csv et identifiants_CE.csv (extranet.arcep.fr/uploads), en latin-1 avec ';'. Téléchargement au plus une fois par semaine dans store.py ; en cas d'échec, l'ancienne copie est gardée et signalée.
- Recherche par plage de tranche.
- data : operateur_attributaire, code, date_attribution, territoire, attribue, virtuel (ONOF, TWIL, CLXN… = numéro d'application, pas « faux »).
- Libellés : « attributaire de la tranche, avant portabilité » et « non attribué selon l'ARCEP au JJ/MM ».
- Dans phone_info, carrier est renommé « opérateur d'origine (phonenumbers) ».
Nouveau fichier app/modules/phone_links.py, sur le modèle de name_links (aucune requête) : Pages Jaunes inverse, 118712, Google, Bing et DuckDuckGo avec les variantes de format entre guillemets, tellows, dorks site:facebook, leboncoin et linkedin. Liste d'annuaires génériques dans un fichier de données partagé.
status.py : catégories numéro, à vérifier soi-même. Dans app.js, bloc « Numéro » en tête, avec les alertes virtuel et non attribué et l'avertissement « numéro d'exemple » pour 0612345678.

**Acceptation** : Tests hors ligne sur un extrait figé de MAJNUM :
- 0644660000 donne ONOF virtuel ;
- 0612345678 donne SFR0 ;
- 0799999999 donne non attribué ;
- 0972010000 donne MIXW.
Recherche d'un numéro en 3 s ou moins avec le cache chaud. Témoin +33612345678 : 0 compte et 0 confirmé. Aucun module PHONE ne fait de requête vers un service qui envoie un SMS ou un appel (test garde-fou vert).

## 10. [domaine] Robustesse domaine/IP : ip_info sans perte et détection CDN, crt.sh avec repli certspotter
**Pourquoi** : Bugs mesurés. Un timeout sur 1 IP sur 4 fait perdre les 4 (gather sans return_exceptions), et la ville de Cloudflare est affichée comme celle du propriétaire. crt.sh tombe souvent (ConnectError à 21 s, JSON invalide).

**Comment** : Commit 1, ip_info.py :
- gather(return_exceptions=True), 1 relance sur timeout, repli ipinfo.io/<ip>/json ;
- dédoublonnage par ASN.
Commit 2 : table CDN_HOSTING_ASN (13335, 16509, 14618, 15169, 54113, 8075, 16276, 12876, 24940, 36459, plus 185.199.108-111.0/24) et motif org/isp. Dans ce cas : data.hosting, géolocalisation masquée, phrase « l'IP décrit l'hébergeur ».
Commit 3, crtsh.py : relance sur ConnectError ou réponse non JSON, timeout 30 s, repli api.certspotter.com/v1/issuances?…&expand=dns_names, data.source.
Tout reste en category=info, jamais compté. HackerTarget est reporté.

**Acceptation** : Tests :
- mock où 1 IP sur 4 lève une exception : 3 résultats ;
- ASN 13335 : hosting=CDN ;
- mock crt.sh en erreur : résultats certspotter.
Live : troyhunt.com sans timeout ip_info, en 25 s ou moins hors Wayback. example.com et le domaine inventé donnent 0 compte.

## 11. [domaine] RDAP en 2 sauts avec repli WHOIS, titulaire masqué, organisation ou personne (fiche 15)
**Pourquoi** : Aucun RDAP ni WHOIS n'est fait aujourd'hui. Pour un .com, le titulaire n'est que chez le registrar. Il faut aussi distinguer une organisation (WIKIMEDIA FRANCE) d'une personne pour ne jamais produire une fausse fiche personne.

**Comment** : Nouveau fichier app/modules/rdap.py (DOMAIN et IP), timeout 12 s par saut : rdap.org, puis links[rel=related] vers le registrar.
- La vCard est lue par rôle.
- redacted[] et les relais (Redacted for Privacy, contact.gandi.net, domain-contact.org, whoisprivacy, withheldforprivacy) sont marqués masqués.
- Événements création, expiration et modification ; liste des NS.
- Repli WHOIS port 43 via le refer de whois.iana.org (en cache). status_detail='network' si tout échoue, sans exception.
Un email en clair hors relais donne un Pivot(EMAIL, strong) vers la tâche 3. Le registrar et ses emails ne sont jamais des pivots. Un contact admin d'organisation n'est jamais un pivot automatique.
Un titulaire organisation donne data.owner_kind=organisation, et app.js affiche une fiche organisation, pas une fiche personne. Pour une IP : netname, org, pays, abuse. « Titulaire en clair » qualifie le domaine, pas un compte.

**Acceptation** : Tests hors ligne sur les JSON enregistrés :
- wikipedia.fr donne une organisation et 0 fiche personne ;
- troyhunt.com donne un titulaire masqué, région QLD, sans nom affiché ;
- kernel.org donne org Linux Foundation, fn masqué.
Live : rdap en 3 s ou moins pour un .fr, repli WHOIS fonctionnel sur dentedreality.com.au. eval_tp domain_cases : wikipedia.fr donne 0 fiche personne, example.com 0 compte.

## 12. [domaine] site_contacts : security.txt, contact, about, mentions légales, et signaux DNS déjà collectés
**Pourquoi** : Le site est la source la plus directe vers son propriétaire (rel=me, security.txt, meta author, mailto), et les TXT et CNAME récupérés par dns_mx sont ignorés.

**Comment** : Nouveau fichier app/modules/site_contacts.py (DOMAIN), au plus 6 GET : security.txt, accepté seulement en text/plain avec une ligne Contact: ; /, /contact, /about et les pages légales choisies d'après les liens de l'accueil.
- Détection des soft-404 par comparaison avec une URL aléatoire.
- Emails : mailto et texte via profile_text.
- rel=me et liens profil hors partage, ce qui donne Pivot(USERNAME, strong, domain=plateforme). Les emails du domaine donnent Pivot(EMAIL, strong).
- meta author va dans data.name.
- Un 403 donne status_detail=blocked et un lien à ouvrir : AUCUN repli curl_cffi.
- Cache de 24 h.
Dans dns_mx.py :
- keybase-site-verification est marqué pour la tâche 13 ;
- CNAME www vers *.github.io donne un pivot fort ; vers netlify, vercel ou pages.dev un pivot faible ;
- SOA rname et DMARC rua passent par le filtre de la tâche 3 ;
- les services vérifiés sont affichés comme info.
Un lien sortant seul donne « probable » au mieux.

**Acceptation** : Tests hors ligne sur le HTML enregistré :
- troyhunt.com/contact donne troy@troyhunt.com (pivot email) et infosec.exchange/@troyhunt ;
- jvns.ca donne Julia Evans, b0rk et github jvns ;
- sebsauvage.net : soft-404 ignoré, aucun faux email fédivers ;
- CNAME tania.netlify.app : pivot faible.
Live : troyhunt.com donne au moins 3 comptes en probable ou mieux en 25 s ou moins hors Wayback. example.com et le domaine inventé donnent 0 compte.

## 13. [domaine] Preuves croisées dans les deux sens (Mastodon verified_at, Bluesky _atproto, Keybase) et règles « propriétaire du domaine »
**Pourquoi** : C'est la seule source de « confirmé » pour l'entrée domaine : des preuves publiées par le titulaire des deux côtés, re-vérifiées sur troyhunt.com et jvns.ca.

**Comment** : Nouveau fichier app/modules/domain_proofs.py (DOMAIN, après site_contacts) :
(a) Mastodon : /api/v1/accounts/lookup?acct=, avec un champ dont verified_at n'est pas nul et qui pointe vers le domaine ;
(b) TXT _atproto.<handle> égal à resolveHandle (public.api.bsky.app) ;
(c) keybase.io/_/api/1.0/user/lookup.json?domain=&fields=basics,proofs_summary : chaque preuve donne un pivot fort, et les preuves dns listent les autres domaines.
La date de la preuve est affichée, avec rétrogradation si la création RDAP (tâche 11) est postérieure. Règles de domaine ajoutées à la table de confirm (tâche 2) :
- confirmé = preuve croisée, ou rel=me plus un second signal indépendant ;
- probable = lien sortant seul, email publié sur un domaine d'organisation, ancienne capture ;
- jamais compté = IP, ASN, CDN, sous-domaines.
Bloc « Identité prouvée » dans la fiche. Rattacher à la fiche 12.

**Acceptation** : Tests hors ligne sur les JSON enregistrés. eval_tp domain_cases :
- troyhunt.com : au moins 3 confirmés (infosec.exchange, X ou GitHub via Keybase, Gravatar via la tâche 3) ;
- jvns.ca : au moins 3 confirmés (social.jvns.ca b0rk, bsky b0rk.jvns.ca, github jvns) ;
- example.com et le domaine inventé : 0 compte ;
- wikipedia.fr : 0 fiche personne.
Durée de 25 s ou moins hors Wayback.

## 14. [nom] Recherche par nom : candidats filtrés et notés (GitHub, Bluesky, Mastodon, Keybase, ORCID) et vue Candidats
**Pourquoi** : L'entrée nom ne fait aujourd'hui aucune requête. Les API publiques mesurées renvoient massivement des homonymes et des imposteurs (4 « Linus Torvalds » sur 5 sur GitHub). Il faut un filtre strict, un score, un plafond « possible » et une présentation qui ne noie pas la page.

**Comment** : Compléter app/core/names.py (amorcé en tâche 5) :
- name_match -> exact | compose | partiel | non, avec normalisation NFKD ;
- score_candidate selon le barème N4 : +3 nom exact, +2 mot-clé, +3 deux sources, −2 prénom composé, −2 compte de moins de 30 jours.
Nouveau fichier app/modules/name_profiles.py, avec les requêtes en parallèle et un timeout d'environ 10 s :
- GitHub search/users fullname puis 5 profils au maximum, quota géré par store.quota et jeton du visiteur s'il existe ;
- Bluesky searchActors ;
- mastodon.social v2/search type=accounts resolve=false ;
- Keybase user_search.json ;
- ORCID expanded-search.
Chaque candidat donne un Result kind=name_candidate, plafonné à « possible » par la tâche 2, avec data.pivots (handle, twitter_username, blog).
Dans app.js, vue NAME :
- bandeau « aucun résultat n'est confirmé par le nom seul » si plus de 10 candidats et pas de mot-clé ;
- onglet Candidats trié par score avec pastilles de critères et bouton « Relancer ce pseudo/email » (sans relance automatique) ;
- onglet À ouvrir (name_links) ;
- candidats de score inférieur à 2 repliés.

**Acceptation** : Tests :
- les 4 imposteurs Torvalds restent « possible » ;
- « Jean » ne correspond pas exactement à « Jean-Luc » ;
- « Zorbak Quilmendre » donne 0 candidat (live).
Live : « Linus Torvalds » donne torvalds (GitHub) et torvalds@social.kernel.org dans le top 3, en 12 s ou moins. « Jean Dupont » sans mot-clé affiche le bandeau, avec au plus 10 cartes dépliées. 0 confirmé pour toute recherche par nom. Le bench email ne change pas.

## Rejeté
- TEL-05 (scraping tellows) : rejeté par les deux sceptiques. La page existe pour chaque numéro, les avis sont anonymes et le score est trompeur (numéro d'exemple noté « Consultant informatique »). Il ne reste qu'un lien, dans la tâche 9.
- Repli curl_cffi impersonate=chrome (D2 sur 403, 9GAG en P9) : c'est un contournement d'empreinte TLS, refusé par le système de permissions et contraire à CLAUDE.md. Un 403 donne « bloqué » et un lien à ouvrir.
- Repli automatique DuckDuckGo HTML pour TEL-02 : anti-robot mesuré (202) et contraire aux CGU. Il reste un lien manuel (tâche 9).
- fxtwitter comme oracle d'existence ou d'absence (P6, P7) : réfuté, 404 « User not found » sur des comptes existants (jack, nickb_1 par intermittence). Lecteur best-effort seulement.
- Deviner des adresses prenom@domaine ou des emails à partir du nom (D1, N7) : le contre-exemple mesuré julia@jvns.ca a un Gravatar sans être publié. Seules les adresses publiées sont des pivots.
- Telegram contacts.importContacts : écrit dans le carnet du visiteur.
- Recopier la taille de page (189 906 octets) comme signature du blocage Reddit : une signature HTML stable est exigée à la place.

## Plus tard
- P7 et N7, variantes de pseudo (app/core/variants.py partagé) : après les tâches 4 et 6, désactivées par défaut. Oracles limités à oEmbed TikTok et SoundCloud, affichage seulement si la variante est corroborée par l'avatar ou Wayback, plafond « possible ». Mesuré : 2 homonymes sur 3 sans garde-fou.
- D7, Wayback du domaine (anciennes pages contact et about, frise) : réutilise app/core/wayback.py (tâche 4). Tâche longue non bloquante, « probable » au maximum, marquée « ancien propriétaire » si la capture précède la création RDAP.
- TEL-02, recherche web du numéro, et N10, dorks par nom : uniquement via SearXNG (fiche 17), après un test réel d'instance (non mesurable ici, docker absent). Liste d'annuaires génériques exclue, aucun pivot automatique, test « numéro ou nom inventé = 0 ».
- TEL-03, Telegram resolvePhone : rejeté en l'état faute de test. À rouvrir après un test réel sur un numéro de TP consentant, prouvant la réponse et l'absence de notification. Derrière « Mes comptes » (fiche 18), plafond quotidien bas, PHONE_NOT_OCCUPIED = inconnu.
- D9, InternetDB et reverse IP : injoignables depuis le réseau de dev (RST et 503 « Web Page Blocked »). À retester depuis le conteneur Debian, puis info seulement, jamais de lien au-delà de 10 domaines ou sur un ASN d'hébergeur.
- D8 partie HackerTarget passive_dns : quota serveur faible (en-têtes X-API-Quota). Après la tâche 10, avec cache 24 h et compteur strict.
- N2, dirigeants (recherche-entreprises.api.gouv.fr) : info seulement, refiltrage strict, seuil de 10 mandats, onglet Entreprises dans la vue de la tâche 14.
- N3, Wikidata comme ancre (P2037, P4033…) : UA avec URL de contact obligatoire (sinon 403), P31=Q5, mot-clé si plusieurs items. Fait passer un candidat en « probable ».
- N5 suite : relance automatique des 2 meilleurs candidats (score de 5 ou plus) en mode avancé seulement, et paramètre context_name.
- N8, StackExchange : instable (1-21 s, ConnectTimeout), seulement sur demande.
- Instance Mastodon « hosnet » (nickc99) et pont TikTok/Google Maps (oldnick42) : aucune voie automatique mesurée. Couverts par « coller un texte » (tâche 8) et marqués hors portée dans eval_tp.
- Fiche 00 (543 possibles) : à traiter en parallèle, sans toucher confirm() en même temps que la tâche 2. Les tâches 7 et 14 vérifient déjà que les possibles n'augmentent pas.

# PLAN 3 : couverture complète par section, sites et ports d'un domaine, refonte visuelle et nouveau nom

> Plan de travail établi le 2026-12-01 à partir des 6 audits de section (email, pseudo, téléphone, domaine/IP, nom, image) et de la proposition UX. Aucun fichier n'a été modifié.
> Ce plan fait suite à `docs/PLAN_DEBAT_2.md` et aux fiches `docs/tasks/2-01` à `2-14`. Les nouvelles fiches seront numérotées `3-01`, `3-02`, etc.

---

## 1. Résumé

**Ce que l'utilisateur a demandé**
1. Pour un domaine, voir les **sites qui y sont associés aujourd'hui** et ceux **qui y étaient associés avant**.
2. Voir les **ports ouverts**, « comme Shodan ».
3. Faire auditer chaque section (Email, Pseudo, Téléphone, Domaine/IP, Nom, Image) pour repérer les informations manquantes.
4. Refondre complètement le visuel pour le rendre plus ergonomique, et trouver un nom définitif.

**Réponse courte**
- **Ports « comme Shodan », sans aucun scan** : Shodan InternetDB (`internetdb.shodan.io/{ip}`), gratuit et sans clé. Il donne les ports, les logiciels (CPE), les CVE déduites, les hostnames et les tags. Il doit être couplé à une **détection CDN**, sinon on affiche les ports de Cloudflare et non ceux de la cible.
- **Sites actuels** :
  - sous-domaines tirés de crt.sh, Cert Spotter et InternetDB, puis **résolus** pour savoir s'ils sont actifs ou morts ;
  - sites co-hébergés sur la même IP (reverse IP HackerTarget), jamais calculés derrière un CDN ou un mutualisé ;
  - historique DNS VirusTotal, si le visiteur a mis sa clé.
- **Sites passés** :
  - Wayback CDX au niveau du domaine : première et dernière capture, hôtes disparus, anciennes pages contact et mentions légales avec leurs emails et téléphones, évolution du titre du site ;
  - RDAP : dates de création et d'expiration du domaine, registrar, titulaire.
- **Manques les plus rentables dans les autres sections** :
  - **Email** : clés PGP vérifiées (keys.openpgp.org) ; XposedOrNot breach-analytics avec de vrais quotas ; adresse noreply GitHub ; qualification de l'adresse (jetable, relais, alias).
  - **Pseudo** : Maigret top 150 (déjà installé mais pas branché) ; preuves Keybase ; lecteurs de profil par API officielles ; comparaison d'avatars par dHash.
  - **Téléphone** : attribution ARCEP (numéro attribué ou non, virtuel, MVNO) ; liens multi-formats ; fiche « Numéro » avec alertes.
  - **Nom** : `names.py` et candidats filtrés ; dirigeants via l'API Recherche d'entreprises ; BODACC ; Wikidata.
  - **Image** : sécurité de `fetch_image` (SSRF), métadonnées XMP, IPTC et PNG, miniature EXIF, HEIC, recherche inversée à partir d'un fichier local.
- **Bugs à corriger d'abord** :
  - SSRF et téléchargement non borné dans `imint.fetch_image` ;
  - `ip_info` perd tous ses résultats si une seule IP échoue ;
  - `dns_mx` fait ses requêtes l'une après l'autre (risque de timeout) ;
  - quotas XposedOrNot faux (25 par heure et 100 par jour sont ignorés) ;
  - clés VirusTotal, AbuseIPDB et GreyNoise saisies mais lues par aucun module ;
  - `rdap` déclaré dans `status.py` alors que le module n'existe pas.
- **Refonte** :
  - une seule page, la recherche toujours visible ;
  - une fiche d'identité en tête, puis les résultats groupés strictement par confiance ;
  - des onglets Fiche, Comptes, Infra, Chronologie, Carte, Graphe et Brut ;
  - thèmes clair et sombre, accessibilité AA ;
  - plan en 9 étapes qui ne casse pas « Mes comptes ».
- **Nom recommandé : Lueur.** Replis : Fanal, puis Sillage.

**Écarté de ce plan (illégal, actif ou contraire aux règles du projet)**
- Scan de ports actif (nmap, masscan) et sondage direct des services de la cible. Seules des données déjà observées par des tiers sont utilisées (InternetDB).
- Bases de fuites avec mots de passe, et champs `passwords_*` des API de fuites.
- Vérification SMTP d'une boîte (Hunter verifier, RCPT TO), parcours « mot de passe oublié » et envoi de SMS.
- HLR payant, Truecaller, Sync.me, GetContact, ignorant.
- Recherche faciale en ligne (PimEyes, FaceCheck).
- Telegram `contacts.resolvePhone` : connexion avec un compte et risque de notification. Reporté tant qu'aucun test réel n'a été fait, et hors des 10 premières tâches.
- Soumission de scans urlscan.io : seule la **recherche** dans les scans existants est autorisée.

---

## 2. Manques par section (dédupliqués, triés par priorité)

Priorité : 1 = haute, 3 = basse. Effort : S (≤ ½ jour), M (1 à 2 jours), L (plus).

### 2.0 Transverse (servent à plusieurs sections)

| Prio | Titre | Info obtenue | Source | Effort |
|---|---|---|---|---|
| 1 | Détection CDN/hébergeur `hosting_kind(asn, org)` | Dire si une IP est Cloudflare, AWS, OVH mutualisé ou GitHub Pages. Sert aussi de garde-fou pour InternetDB, le reverse IP, la réputation et la géolocalisation. | Table ASN locale + org/isp ipwho.is | S |
| 1 | Preuves Keybase (par pseudo, par empreinte PGP, par domaine) | Comptes prouvés cryptographiquement (GitHub, X, Reddit, HN, domaines), avec vérification de `proof_state` | `keybase.io/_/api/1.0/user/lookup.json` (sans clé) | S |
| 2 | Comparaison d'avatars dHash (fiche 2-06) | Relier des comptes qui utilisent la même photo : Gravatar, profils, image analysée. Avatars par défaut exclus, dHash calculé après `exif_transpose` et aussi en miroir. | `imint.dhash` + `hamming` existants, nouveau `app/core/avatars.py` | M |
| 2 | Extraction de téléphones dans les textes | Les numéros E.164 trouvés dans les bios, les captures Wayback et les pages contact deviennent des pivots et des ancres de corrélation | `phonenumbers.PhoneNumberMatcher` (Leniency.VALID) dans `profile_text.py` | M |
| 3 | SearXNG et dorks automatiques (fiche 17) | Mentions réelles d'un email, d'un nom ou d'un numéro, gardées seulement si la valeur exacte figure dans le titre ou l'extrait | SearXNG auto-hébergé | M |

### 2.1 Email

| Prio | Titre | Info obtenue | Source | Effort |
|---|---|---|---|---|
| 1 | Clés PGP vérifiées (keys.openpgp.org) puis Keybase par empreinte | Nom complet, autres adresses vérifiées (pivots forts), date de création de la clé, empreinte. Keybase donne ensuite les preuves de comptes. | `keys.openpgp.org/vks/v1/by-email/` (1 requête par minute, rafale de 50) | S |
| 1 | XposedOrNot breach-analytics et vrais quotas | Catégories de données exposées, frise par année, pastes, secteur, sans aucun mot de passe. Un 429 affiche « quota » au lieu de « ne répond pas ». | `api.xposedornot.com/v1/breach-analytics` (25 par heure, 100 par jour) | S |
| 1 | Proton et WKD | Existence d'une adresse Proton et date de sa clé. Clé publiée par le domaine (WKD). | `mail-api.proton.me/pks/lookup`, `/.well-known/openpgpkey/` | M (comportement Proton sur une adresse inexistante à mesurer avant intégration) |
| 2 | GitHub : noreply, search/users, search/code avec token | Login déduit sans requête depuis `ID+login@users.noreply`. Compte dont l'email public correspond. Fichiers publics qui contiennent l'adresse. | API GitHub | S |
| 2 | Qualification de l'adresse | Jetable, relais (Apple, Firefox Relay, DuckDuckGo, SimpleLogin), adresse de rôle, +tag, forme canonique Gmail. Les pivots sont désactivés si l'adresse ne désigne personne. | Liste CC0 disposable-email-domains embarquée, sans réseau | S |
| 2 | Fournisseur de messagerie et tenant Microsoft 365 | Google Workspace, M365, Proton, OVH ; nom de l'organisation M365. Interrogé avec une adresse générique du domaine, jamais celle de la cible. | MX et SPF déjà collectés + `getuserrealm.srf` | S |
| 2 | LeakCheck public (recoupement des fuites) | Deuxième liste de sources de fuites, sans données. Une fuite vue des deux côtés passe en « probable », jamais en « confirmé ». | `leakcheck.io/api/public` (1 requête par seconde) | S |
| 2 | Parcours domaine depuis un email pro | RDAP, contacts du site et Wayback du domaine. Ces informations sont classées « contexte du domaine », pas « comptes de la personne ». | Modules domaine (section 2.4) avec la garde `is_webmail` | M |
| 3 | Catalogue HIBP pour filtrer les fuites | Les fuites IsFabricated ou IsSpamList ne créent plus de compte « possible ». Contribue à la tâche 00. | `haveibeenpwned.com/api/v3/breaches` (catalogue gratuit) | S |
| 3 | Gravatar v3, Libravatar, dHash de l'avatar | Liens vérifiés, fuseau horaire, avatar fédéré, ancre d'avatar | `api.gravatar.com/v3`, `seccdn.libravatar.org` | M |
| 3 | Liens « À ouvrir » email | Dorks : PDF, pastes, GitHub, intelx en lien seulement | Aucune requête | S |
| 3 | Hunter et EmailRep (clé du visiteur) | Pages où l'adresse a été vue, nom et poste. Le contrôle SMTP de Hunter est exclu. | API avec clé gratuite | M |

### 2.2 Pseudo

| Prio | Titre | Info obtenue | Source | Effort |
|---|---|---|---|---|
| 1 | Maigret top 150 (déjà installé, jamais importé) | Couverture qui passe de 43 à environ 150 sites, avec nom, bio, lieu, image et liens (socid-extractor) | `maigret==0.6.6` en local, liste noire apprise sur un pseudo aléatoire | M |
| 1 | Lecteurs de profil par API officielles | Nom, bio, lieu, site, avatar, date de création, liens déclarés (GitHub, GitLab, Bluesky, HN, Chess.com, Lichess, Steam) | API publiques sans clé, lancées seulement sur les comptes déjà trouvés | M |
| 1 | Preuves Keybase | Voir 2.0 : les seuls « confirmés » réellement possibles pour une recherche par pseudo | Keybase | S |
| 2 | Comparaison d'avatars dHash | Voir 2.0 | Local | M |
| 2 | Emails des commits publics GitHub et UID PGP de `github.com/{u}.gpg` | Passage d'un pseudo à un email (2 au plus, bots et noreply exclus) | API GitHub events | S |
| 2 | Historique Reddit (Arctic Shift) | Existence du compte même si reddit.com bloque, dates d'activité, subreddits fréquentés, emails et AKA laissés dans les commentaires | `arctic-shift.photon-reddit.com/api` | S |
| 2 | user-scanner en mode pseudo | Deuxième moteur de vérification qui fait jouer la règle (b) | `user-scanner` déjà installé, sans la catégorie adulte | S |
| 2 | TOP WMN et Wayback élargis | Instagram, HN et Mastodon dans le TOP. Wayback sur YouTube, GitHub, Twitch, Steam, Telegram, Linktree. | Données locales + CDX | S |
| 3 | Fédivers (lookup sur 6 à 8 instances) | Bio et liens `verified_at` (preuve forte) | API Mastodon publique | S |
| 3 | Pages de liens (Linktree, about.me, beacons) | Comptes déclarés par la personne elle-même, qui deviennent des pivots forts | `__NEXT_DATA__` de la page publique | S |
| 3 | Variantes du pseudo | Comptes sous des formes proches, plafonnés à « possible », seulement en mode approfondi | Génération locale | S |

### 2.3 Téléphone

| Prio | Titre | Info obtenue | Source | Effort |
|---|---|---|---|---|
| 1 | Attribution ARCEP (fiche 2-09) | Opérateur attributaire réel (y compris MVNO), date d'attribution, numéro **non attribué** (environ 16 % des 06/07 « valides »), numéro virtuel ou d'application | MAJNUM.csv et identifiants_CE.csv (data.gouv.fr, gratuits) | M |
| 1 | Liens multi-formats | Moteurs, dorks (leboncoin, PDF, réseaux), annuaires inversés avec les 6 écritures du numéro | Aucune requête | S |
| 1 | Fiche « Numéro » et alertes | Numéro d'exemple ou fictif, non attribué, virtuel, surtaxé, VoIP. Liens `wa.me`, `t.me` et `signal.me` ouverts par le visiteur, que l'outil ne vérifie pas. | `phonenumbers` + plages fictives ARCEP en dur | S |
| 2 | Numéro comme ancre de corrélation | Le même E.164 dans deux sources indépendantes établit un lien de preuve | Voir 2.0 | M |
| 2 | Signalements (liens) | Démarchage, arnaque ; éditeur d'un numéro SVA (infosva) | tellows, doisjerepondre, infosva : liens seulement | S |
| 3 | Plans de numérotation étrangers | Opérateur et statut d'attribution pour la Belgique, la Suisse, le Canada et les États-Unis | BIPT, OFCOM, CNAC, NANPA (à vérifier un par un) | M |
| 3 | Pivot entreprise | SIREN et dirigeants si le numéro est celui d'une société | Dorks annuaire-entreprises et societe.com | S |

### 2.4 Domaine / IP (demande prioritaire de l'utilisateur)

| Prio | Titre | Info obtenue | Source | Effort |
|---|---|---|---|---|
| 1 | **Ports ouverts : Shodan InternetDB** | Ports, CPE, CVE déduites (jamais présentées comme confirmées), hostnames de l'IP, tags (cdn, vpn, self-signed). Un 404 signifie « aucune donnée », pas une erreur. | `internetdb.shodan.io/{ip}`, sans clé ni scan | S |
| 1 | Détection CDN et robustesse d'`ip_info` (fiche 2-10) | Pas de ville Cloudflare affichée comme lieu du propriétaire. Une IP qui échoue ne fait plus perdre les autres. Dédoublonnage par ASN. | Table ASN locale | S |
| 1 | **Sites passés : Wayback CDX du domaine** | Première et dernière capture, hôtes disparus, anciennes pages contact et mentions légales (emails, téléphones, avec la date de publication), titres du site dans le temps | `web.archive.org/cdx/search/cdx?matchType=domain` | M |
| 1 | **Sites actuels : reverse IP, hostsearch, historique DNS** | Autres domaines sur la même IP (jamais calculés pour un CDN ou un mutualisé de plus de 50 sites), sous-domaines avec leur IP actuelle. Avec la clé VirusTotal : IP passées du domaine. | HackerTarget (sans clé, environ 50 requêtes par jour), VirusTotal v3 (clé du visiteur) | M |
| 1 | RDAP / WHOIS (fiche 2-11) | Registrar, dates de création, d'expiration et de modification, statuts, titulaire s'il n'est pas masqué, âge du domaine. Pour une IP : netname, bloc, organisation. | `rdap.org`, `rdap.nic.fr`, repli WHOIS 43 | M |
| 2 | Sous-domaines actifs ou morts | Fusion de crt.sh, Cert Spotter, Wayback, InternetDB et VirusTotal. Résolution DNS de 50 sous-domaines au plus. Détection du wildcard. CNAME vers des services tiers. | dnspython + `api.certspotter.com` (repli de crt.sh) | M |
| 2 | Page d'accueil et contacts (fiche 2-12 étendue) | security.txt, mailto, rel=me, CMS et serveur, ID Analytics, GTM et AdSense (qui relient plusieurs sites), hash mmh3 du favicon | Au plus 6 GET normaux (une visite, pas un scan) + `mmh3` | M |
| 2 | Réputation (clés déjà stockées) | VirusTotal (seuil d'au moins 3 moteurs), AbuseIPDB, GreyNoise (sans clé, 10 par jour) | API avec la clé du visiteur | M |
| 2 | Liens « Ouvrir » infra | Shodan host, Censys, SecurityTrails, DNSDumpster, urlscan, ViewDNS, BuiltWith, Wayback | Aucune requête | S |
| 3 | ASN et BGP via RIPEstat | Préfixe, détenteur de l'ASN, contact abuse (jamais un pivot), RPKI ; repli si ipwho.is échoue | `stat.ripe.net/data/…` | S |
| 3 | Signaux DNS | Jetons de vérification (Google, MS, Facebook, Atlassian…), MTA-STS, BIMI, sélecteurs DKIM, CNAME de `www` (un CNAME vers `github.io` donne un pseudo fort) | dnspython | S |
| 3 | urlscan.io (recherche seulement) | Captures historiques, IP au moment du scan, domaines contactés par la page | `urlscan.io/api/v1/search` (clé du visiteur conseillée) | M |

### 2.5 Nom

| Prio | Titre | Info obtenue | Source | Effort |
|---|---|---|---|---|
| 1 | `names.py` et `name_profiles` (fiche 2-14) | Comptes GitHub, Bluesky, Mastodon et Keybase au nom exact, notés et plafonnés à « possible », relance manuelle seulement | API publiques sans clé | M |
| 1 | Dirigeants d'entreprise (API Recherche d'entreprises) | Sociétés dirigées, qualité, année de naissance, commune du siège, état. C'est le meilleur critère pour départager des homonymes. | `recherche-entreprises.api.gouv.fr` (sans clé) | S |
| 1 | Mot-clé structuré (lieu, année) | `classify_keyword` sert de filtre aux registres et de critère de score | `geo.api.gouv.fr` | S |
| 2 | BODACC | Créations, ventes, procédures collectives, radiations, avec ville et date | API Opendatasoft DILA | S |
| 2 | Wikidata | Comptes déclarés (P2002, P2037, P4033…) qui deviennent des pivots forts, pour les personnes notables | `wikidata.org/w/api.php` | S |
| 2 | Recoupement du nom affiché et pseudos dérivés | Les résultats dont `fullname` correspond reçoivent le critère `nom_identique`. 3 pseudos proposés en boutons, jamais lancés automatiquement. | Interne | M |
| 2 | Académique (OpenAlex, HAL, ORCID) | Affiliations successives, ORCID, thèse | API publiques | M |
| 3 | Registres publics locaux (élus, HATVP, RPPS, décès matchID) | Mandats, profession de santé, décès éventuel | CSV indexés en SQLite + matchID | L |
| 3 | Liens enrichis | Ordre inversé « Nom Prénom », Pappers, Societe.com, Légifrance, presse régionale, Pages Blanches avec la ville | Aucune requête | S |

### 2.6 Image (IMINT / GEOINT)

| Prio | Titre | Info obtenue | Source | Effort |
|---|---|---|---|---|
| 1 | **Sécurité de `fetch_image`** (bug) | Plus de SSRF vers le LAN : `is_global` vérifié à chaque redirection. Téléchargement en flux coupé à 15 Mo. Plafond de 50 Mpx contre les bombes de décompression. | `app/core/icons.py:74` à réutiliser | S |
| 1 | Métadonnées complètes | XMP (historique Photoshop), IPTC (ville, légende), blocs texte PNG (prompts d'IA), CameraOwnerName, LensSerialNumber, heure UTC et direction du GPS | Pillow + `defusedxml`, ExifTool en option | S |
| 1 | Miniature EXIF comparée à l'image | Révèle un recadrage ou un floutage : la miniature garde souvent l'original | Pillow IFD1, sans dépendance | S |
| 1 | Comparaison avec les avatars de la recherche | Indique quels comptes trouvés utilisent cette photo, et permet d'envoyer un avatar à l'analyse en un clic | Tâche 2-06 + paramètre `search_id` | M |
| 2 | Recherche inversée depuis un fichier local | Envoi en un clic vers Yandex, TinEye, Lens et Bing par un formulaire du navigateur. Le serveur ne publie rien. | Formulaires publics (champs à retester avec une image de paysage) | S |
| 2 | HEIC, HEIF, AVIF | Les photos d'iPhone, qui ont les EXIF et le GPS les plus complets, ne sont plus « illisibles » | `pillow-heif` | S |
| 2 | Indices de l'URL | Identifiant de photo Facebook, dates des snowflakes Discord et X, Last-Modified, première capture Wayback | Décodage local + CDX | S |
| 2 | OCR et pivots | Téléphones, emails, domaines et @pseudos visibles dans l'image, validés avant d'être proposés | Tesseract ou RapidOCR en local | M |
| 2 | Indices de retouche ou de génération | ELA (à interpréter, jamais un verdict), qualité JPEG estimée, incohérences de dates, manifeste C2PA, DigitalSourceType | Pillow + `c2pa-python` | M |
| 2 | Aperçu servi par le serveur (confidentialité) | L'hébergeur de l'image ne voit plus l'IP de l'enquêteur | Aperçu base64 renvoyé par `/api/image` | S |
| 3 | Visages en local (YuNet et SFace) | Visages recadrés pour la recherche inversée, ressemblance avec les avatars de la recherche seulement. Rien n'est stocké. Désactivé par défaut (donnée biométrique, RGPD art. 9). | OpenCV + modèles ONNX locaux | M |
| 3 | Aide à la géolocalisation sans GPS | Pays compatibles avec le fuseau, candidats OSM pour les enseignes lues, position du soleil | Table locale, Nominatim, Overpass | L |

---

## 3. Les 10 tâches à faire en premier (dans l'ordre)

Règles communes à toutes les tâches :
- Une fiche `docs/tasks/3-NN-….md` par tâche.
- Tests hors ligne avec des réponses simulées : `pytest -q` doit rester vert.
- Le module apparaît dans la liste des modules et dans `INFO_MODULES` ou `LINK_MODULES` s'il n'est pas un compte.
- Un commit par tâche, avec la mise à jour de `HANDOFF.md`.

### 3-01. Sécuriser l'analyse d'image (SSRF, taille, bombe de décompression, aperçu)
- **Fichiers** : `app/core/imint.py`, `app/core/icons.py` (vérification `is_global` déplacée dans une fonction partagée, par exemple `app/core/netguard.py`), `app/main.py`, `app/static/image.js`, `tests/test_imint.py`.
- **À faire** :
  - `fetch_image` en `client.stream`, avec les redirections suivies à la main et `is_global` vérifié à chaque saut ;
  - coupure à 15 Mo ;
  - `Image.MAX_IMAGE_PIXELS = 50_000_000` et `DecompressionBombWarning` transformé en erreur ;
  - dHash calculé après `exif_transpose` ;
  - aperçu renvoyé en base64 par le serveur ;
  - `revokeObjectURL` côté navigateur.
- **Fini quand** :
  - les tests prouvent qu'une URL vers `127.0.0.1`, `192.168.x`, ou une redirection vers l'une d'elles, est refusée ;
  - un flux de 20 Mo est coupé ;
  - une image de 60 Mpx est refusée ;
  - `image.js` n'émet plus aucune requête vers l'hôte distant.

### 3-02. Détection CDN et ports ouverts passifs (Shodan InternetDB)
- **Fichiers** :
  - `app/core/domains.py` : `CDN_HOSTING_ASN` et `hosting_kind()` ;
  - `app/core/dnsutil.py` (nouveau) : `_resolve` déplacé depuis `ip_info.py` ;
  - `app/modules/ip_info.py` : `gather(return_exceptions=True)`, try/except sur ipwho.is, dédoublonnage par ASN, géolocalisation masquée pour un CDN ;
  - `app/modules/internetdb.py` (nouveau) ;
  - `app/core/status.py` ;
  - `tests/test_internetdb.py`, `tests/test_ip_info.py`.
- **Fini quand** :
  - pour une IP simulée, le module renvoie ports, CPE, CVE (15 au plus avec le total), hostnames, tags et le lien shodan.io ;
  - un 404 donne « aucune donnée Shodan » et `exists=False` ;
  - une IP Cloudflare affiche « ports du CDN, pas du serveur d'origine » sans ville ni carte ;
  - un timeout sur 1 IP sur 4 laisse les 3 autres affichées ;
  - cache de 24 h.

### 3-03. Sites passés : Wayback au niveau du domaine
- **Fichiers** : `app/core/wayback.py` (`cdx_domain`), `app/modules/wayback_domain.py` (nouveau), `app/core/profile_text.py` (réutilisé), `tests/test_wayback_domain.py`.
- **Fini quand** :
  - le module renvoie `first_seen`, `last_seen`, la liste des hôtes historiques (marqués « vu archivé seulement ») et les titres de la page d'accueil à la première et à la dernière capture ;
  - les emails et téléphones des pages contact, about et mentions légales archivées (3 URL par motif au plus, la plus ancienne et la plus récente) apparaissent avec l'année de publication ;
  - les emails du domaine deviennent des pivots forts, les emails externes des pivots faibles ;
  - les adresses de démo ou de thème sont filtrées ;
  - timeout de 60 s respecté.

### 3-04. Sites actuels : sous-domaines actifs ou morts, co-hébergement, historique DNS
- **Fichiers** :
  - `app/modules/crtsh.py` : relance et repli Cert Spotter, `data.source` ;
  - `app/core/subdomains.py` (fusion des sources) ;
  - `app/modules/subdomain_resolve.py` ;
  - `app/modules/reverse_ip.py` (HackerTarget) ;
  - `app/modules/virustotal.py` (clé du visiteur) ;
  - `tests/`.
- **Fini quand** :
  - chaque sous-domaine est marqué actif (A ou CNAME) ou mort, au plus 50 résolus avec un sémaphore de 20 ;
  - un wildcard est détecté et signalé ;
  - les CNAME vers Heroku, github.io, S3 ou Azure sont signalés ;
  - le reverse IP n'est **jamais** appelé pour un CDN ou un cloud ;
  - au-delà de 50 voisins, la mention « mutualisé, non significatif » s'affiche ;
  - « API count exceeded » donne `status_detail='rate_limited'` ;
  - sans clé VirusTotal, `action_required` avec un lien vers `/comptes` ;
  - chaque sous-domaine est cliquable pour lancer une nouvelle recherche.

### 3-05. RDAP / WHOIS (fiche 2-11)
- **Fichiers** : `app/modules/rdap.py` (nouveau ; `status.py` l'attend déjà), `tests/test_rdap.py`.
- **Fini quand** :
  - pour un domaine : registrar, dates de création, d'expiration et de modification, statuts, NS, titulaire ou organisation ;
  - pour une IP : netname, bloc, organisation, pays ;
  - les relais de confidentialité et les emails abuse ou registrar ne deviennent jamais des pivots ;
  - l'âge du domaine est calculé, avec l'alerte « moins de 30 jours » ;
  - repli WHOIS 43 testé ;
  - le `.fr` passe par `rdap.nic.fr`.

### 3-06. XposedOrNot : quotas réels, breach-analytics, moins de bruit
- **Fichiers** : `app/modules/xposedornot.py`, `app/core/breach_catalog.py` (catalogue HIBP en cache de 7 jours), `app/core/investigation.py`, `docs/tasks/00-bruit-possibles.md`.
- **Fini quand** :
  - quotas `('xposedornot_h', 25, 3600)` et `('xposedornot_d', 100, 86400)` en place ;
  - un 429 donne `status_detail='quota'` ;
  - `data.exposed_categories` et `data.timeline` sont remplis, sans aucun champ lié aux mots de passe ;
  - les fuites IsFabricated ou IsSpamList ne créent plus de compte ;
  - une fuite seule ne crée plus de « possible » sans corroboration ;
  - le nombre de possibles sur `test@gmail.com` au banc (2-01) baisse nettement, et le chiffre est noté dans HANDOFF.

### 3-07. Clés PGP et Keybase (email et pseudo)
- **Fichiers** :
  - `app/core/pgp.py` : parseur des paquets User ID et de la date de clé ;
  - `app/modules/pgp_keys.py` (EMAIL) ;
  - `app/modules/keybase.py` (USERNAME, plus recherche par empreinte et par domaine) ;
  - `app/core/investigation.py` : `EMAIL_LINKED`, sources directes, règle « confirmé (preuve Keybase) » ;
  - `tests/`.
- **Fini quand** :
  - avec une clé armurée de test, on obtient le nom, les autres adresses (pivots EMAIL forts), la date et l'empreinte ;
  - quota de 1 requête par minute et cache de 7 jours ;
  - chaque preuve Keybase avec `proof_state=1` donne un pivot fort avec domaine ;
  - une preuve révoquée est ignorée ;
  - le paramètre `key_fingerprint` est testé réellement avant activation, et le résultat est noté dans la fiche.

### 3-08. Maigret top 150 (fiche 2-07)
- **Fichiers** : `app/modules/maigret_mod.py`, `app/modules/maigret_all.py` (`enabled=False`), `app/core/investigation.py` (`DOMAIN_ALIASES`), `tests/test_maigret_mod.py`.
- **Fini quand** :
  - la base est chargée une seule fois ;
  - le module tourne en parallèle de wmn en vague 1 ;
  - seuls les CLAIMED dont `url_user` contient le pseudo donnent une carte, avec fullname, bio, image et links ;
  - **0 CLAIMED** sur un pseudo aléatoire au banc, ce qui alimente la liste noire ;
  - la règle (b) joue entre wmn et Maigret sur le même domaine.

### 3-09. Téléphone : fiche Numéro, liens multi-formats, numéros d'exemple, puis ARCEP
- **Fichiers** :
  - `app/modules/phone_info.py` : `is_example`, plages fictives ARCEP ; « carrier » renommé « opérateur d'origine » ; commentaire « le numéro existe » corrigé ;
  - `app/modules/phone_links.py` (nouveau) et `app/resources/phone_directories.json` ;
  - `app/modules/phone_arcep.py` (fiche 2-09, bisect sur les tranches, données hebdomadaires avec repli et date) ;
  - `app/static/app.js` : `renderPhoneCard` ;
  - `tests/`.
- **Fini quand** :
  - `+33612345678` donne une alerte « numéro d'exemple » et N liens, tous avec `exists=None` ;
  - `0644660000` donne ONOF (virtuel) ;
  - `0799999999` donne « non attribué » ;
  - la fiche Numéro est affichée avant les onglets, avec la mention « attributaire de la tranche, avant portabilité ».

### 3-10. Nom : `names.py`, mot-clé structuré, dirigeants d'entreprise
- **Fichiers** :
  - `app/core/names.py` : `normalize`, `name_match`, `score_candidate`, `classify_keyword` ;
  - `app/core/inputs.py` : séparation prénom et nom, particules ;
  - `app/modules/name_companies.py` ;
  - `app/modules/name_profiles.py` (fiche 2-14, avec Wikidata à la place d'ORCID) ;
  - `app/static/app.js` : onglet Candidats et bandeau homonymes ;
  - `tests/test_names.py`.
- **Fini quand** :
  - « Zorbak Quilmendre » donne 0 candidat ;
  - « Jean Dupont, Lyon » filtre les dirigeants par commune ou département ;
  - les candidats sont triés par score et plafonnés à « possible » ;
  - aucune relance automatique ;
  - au-delà de 10 candidats sans mot-clé, le bandeau « homonymes » s'affiche.

**Juste après les 10 tâches** :
- comparaison d'avatars (2-06) et lecteurs de profil (2-05) ;
- site_contacts et traceurs (2-12) ;
- métadonnées XMP, IPTC et PNG, miniature EXIF et HEIC ;
- qualification de l'adresse email et noreply GitHub ;
- réputation VirusTotal, AbuseIPDB et GreyNoise ;
- BODACC et Wikidata ;
- liens « Ouvrir » infra.

**Refonte visuelle** : elle avance en parallèle (section 4). Les étapes 0 à 2 peuvent commencer tout de suite. L'onglet Infra (étape 5) suit les tâches 3-02 à 3-05.

---

## 4. Refonte visuelle

### 4.1 Ce qui gêne aujourd'hui
1. Le grand titre et le fond lumineux décoratif poussent la barre de recherche vers le bas.
2. Six cartes de chiffres de même taille : « Non trouvés » et « Sans réponse » pèsent autant que « Confirmés ».
3. Le graphe en étoile occupe 5/12 de la largeur et reste fixe pendant le défilement, pour peu d'information.
4. Il n'y a pas de vue propre à chaque type d'entrée : un domaine s'affiche en cartes de comptes.
5. `image.html` reproduit le bloc `#img-result` de `index.html`.
6. Accessibilité :
   - statut indiqué par la couleur seule ;
   - onglets sans `role="tab"` ni `aria-selected` ;
   - boutons de type sans `aria-checked` ;
   - progression sans `aria-live` ;
   - `prefers-reduced-motion` ignoré ;
   - gris `--faint` à environ 3:1 ;
   - emoji dans le bouton « Fichier ».
7. Sombre imposé, et `backdrop-filter` coûteux sur mobile.
8. `comptes.html` charge le même `style.css` sans numéro de version : toute refonte du fichier touche aussi « Mes comptes ».

### 4.2 Principes
- **Une seule page, la recherche toujours visible.** La barre se réduit en haut dès qu'une recherche démarre. Raccourcis `/` et `Ctrl+K`.
- **La fiche d'abord, les preuves ensuite.** Chaque fait indique sa source et le nombre de sources qui concordent.
- **Groupes de confiance stricts, jamais mélangés** :
  - ✓ Confirmés : ouverts, avec la preuve visible ;
  - ◐ Possibles : repliés ;
  - ? Sans réponse : regroupés par cause ;
  - – Non trouvés : seulement dans « Détails techniques ».
- **Onglets** : Fiche · Comptes · Infra · Chronologie · Carte · Graphe · Brut. Un onglet vide reste affiché, grisé avec le compteur à 0.
- **Le statut ne repose jamais sur la seule couleur** : chaque niveau a une forme et un mot.
- **Résultats en continu sans saut de mise en page** : squelettes de chargement, ajout en fin de section, liseré « nouveau » pendant 2 s, tri final seulement à la fin ou au clic sur « Trier ».

### 4.3 Maquette de l'accueil
```
┌──────────────────────────────────────────────────────────────────────────┐
│ ◉ Lueur                                 18 modules ▾   Mes comptes   ◐/☀ │
├──────────────────────────────────────────────────────────────────────────┤
│                   Ce qui reste visible de vous en ligne.                 │
│   ┌────────────────────────────────────────────────────────────────┐     │
│   │ [Auto ▾] │ email, pseudo, +33…, domaine, IP, nom, image  │ ⏎ │     │
│   └────────────────────────────────────────────────────────────────┘     │
│     Détecté : EMAIL · 9 modules        [□ Mode approfondi (≈690 sites)]  │
│   ┌ Email ┐ ┌ Pseudo ┐ ┌ Téléphone ┐ ┌ Domaine/IP ┐ ┌ Nom ┐ ┌ Image ┐    │
│   │ 9 mod.│ │ 6 mod. │ │  3 mod.   │ │   7 mod.   │ │liens│ │ 4 mod.│    │
│   └───────┘ └────────┘ └───────────┘ └────────────┘ └─────┘ └───────┘    │
│   Récentes ───────────────────────────────────────────────────────────    │
│   ✉ test@exemple.fr   12 conf. · il y a 2 h                         ›    │
│   ⓘ Google non connecté : GHunt inactif.  [Connecter]  [Plus tard]       │
│   Usage légal : soi-même, personnes consentantes, CTF.                   │
└──────────────────────────────────────────────────────────────────────────┘
```
- Glisser une image n'importe où sur la page bascule le type sur Image.
- « Récentes » n'est affiché que si la route d'historique existe.

### 4.4 Maquette des résultats (≥ 1100 px)
```
┌──────────────────────────────────────────────────────────────────────────┐
│ ◉ Lueur │ [EMAIL] test@exemple.fr                    ⏎ │ ■ Stop │ ⋯     │
├──────────────────────────────────────────────────────────────────────────┤
│ ▓▓▓▓▓▓▓▓▓▓▓▓▓▓░░░░░  14/18 modules · 11 s   ✓ 12  ◐ 5  ? 9   [Détails ▾] │
├──────────────────────────────────────────────────────────────────────────┤
│ Fiche │ Comptes 17 │ Infra 6 │ Chronologie 23 │ Carte 2 │ Graphe │ Brut   │
├───────────────────────────────────────────┬──────────────────────────────┤
│ ┌──────┐  Jane Doe            ✓ 3 sources │ PISTES À RELANCER            │
│ │photo │  Lyon, FR · Dev @Acme   ✓ 2      │ @janedoe   (Gravatar)   ▶    │
│ │ ×3   │  jane@… · @janedoe · +33…        │ jd@acme.io (commit)     ▶    │
│ └──────┘  Avatars identiques sur 4 sites  │ ─────────────────────────    │
│ ✓ CONFIRMÉS (12)                          │ FUITES (noms seuls)          │
│ ┌─────────────────┐ ┌─────────────────┐   │ • Canva 2019  • Adobe 2013   │
│ │▣ GitHub    ✓    │ │▣ X         ✓    │   │ ─────────────────────────    │
│ │ @janedoe        │ │ @janedoe        │   │ ACTIONS                      │
│ │ Preuve: même    │ │ Preuve: lien    │   │ [Exporter JSON] [Rapport]    │
│ │ avatar+Gravatar │ │ Gravatar        │   │ [Relancer modules en échec]  │
│ └─────────────────┘ └─────────────────┘   │                              │
│ ▸ ◐ POSSIBLES (5)                         │                              │
│ ▸ ? SANS RÉPONSE (9)   anti-bot 6 · délai 3                              │
│ ▸ – Non trouvés (131)  (détails techniques)                              │
└───────────────────────────────────────────┴──────────────────────────────┘
```

**Onglet Infra** : il répond directement à la demande « sites actuels, sites passés, ports ». Aucun scan actif.
```
│ Domaine acme.io   RDAP : créé 2015 · OVH · expire 2027 · âge 11 ans      │
│ ┌ IP & ports (InternetDB) ──┐ ┌ DNS ────────────┐ ┌ Sous-domaines ──────┐│
│ │51.x.x.x  AS16276 OVH  FR  │ │A  51.x.x.x      │ │ mail.acme.io  actif ││
│ │ 22 ssh · 80 http · 443 tls│ │MX mx1.ovh.net   │ │ old.acme.io   mort  ││
│ │ CVE déduites : 2  ↗Shodan │ │SPF ✓ DMARC ✗    │ │ …    [+38]          ││
│ └───────────────────────────┘ └─────────────────┘ └─────────────────────┘│
│ ┌ Sites actuels sur la même IP ┐ ┌ Sites passés (Wayback) ──────────────┐│
│ │ acme-shop.fr · jdoe.dev      │ │ 2015 ▮▮▮▯▯▮▮▮▮ 2026                  ││
│ │ (CDN/mutualisé : masqué)     │ │ /contact 2016 : jane@acme.io  ▶      ││
│ └──────────────────────────────┘ └──────────────────────────────────────┘│
```
- **Chronologie** : axe vertical par année. Création de compte, certificats, captures Wayback, fuites, date EXIF, RDAP. Chaque point indique sa source.
- **Carte** : iframe OpenStreetMap avec les points EXIF GPS, la géolocalisation IP marquée « approximative » (jamais affichée pour un CDN) et les lieux de profil. Une légende indique la confiance de chaque point.
- **Graphe** : graphe d'entités (email → pseudos → comptes → domaines) qui montre les chemins de pivot. SVG fait maison ou bibliothèque recopiée en local, sans CDN. Un clic sur un nœud filtre les autres vues. Une liste textuelle équivalente est toujours disponible.

**Mobile (< 640 px)**
```
┌────────────────────────┐
│ ◉  [test@exe…   ] ⏎  ⋯ │
│ ▓▓▓▓▓░ 14/18 · ✓12 ◐5  │
├────────────────────────┤
│ [photo] Jane Doe       │
│ Lyon · ✓3 sources      │
│ ✓ CONFIRMÉS (12)       │
│ ┌────────────────────┐ │
│ │▣ GitHub ✓ @janedoe │ │
│ └────────────────────┘ │
│ ▸ ◐ Possibles (5)      │
├────────────────────────┤
│ Fiche Comptes Infra ⋯  │  ← onglets en bas, zones tactiles ≥ 44 px
└────────────────────────┘
```
La colonne « Pistes / Fuites / Actions » devient un panneau qui s'ouvre depuis le bas.

### 4.5 Tokens CSS
Ambre « lueur » pour la marque et les actions. Les couleurs de confiance sont distinctes de l'ambre. « Sans réponse » est neutre : c'est une absence de donnée, pas une alerte. Contraste visé : AA (4,5:1), à vérifier avec un outil.
```css
:root {
  --bg:#F7F7F5; --surface:#FFFFFF; --surface-2:#F0F0EC; --border:#E2E2DC; --border-strong:#C9C9C1;
  --text:#16181D; --text-2:#4A505C; --text-3:#6B7180;
  --accent:#B86E00; --accent-fg:#FFFFFF; --accent-soft:#FDF1DC; --focus:#B86E00;
  --ok:#157F3D;    --ok-soft:#E3F5EA;     /* ✓ confirmé */
  --maybe:#1D5FBF; --maybe-soft:#E4EEFB;  /* ◐ possible */
  --none:#5E6472;  --none-soft:#ECEDF0;   /* ? sans réponse / – non trouvé */
  --danger:#B42318; --danger-soft:#FDECEA;
  --radius-sm:6px; --radius:10px; --radius-lg:14px;
  --shadow:0 1px 2px rgba(0,0,0,.06),0 4px 16px rgba(0,0,0,.06);
  --space:4px;
  color-scheme: light dark;
  /* alias de transition pour « Mes comptes » */
  --panel:var(--surface); --line:var(--border); --muted:var(--text-2); --found:var(--ok);
}
@media (prefers-color-scheme: dark) { :root:not([data-theme="light"]) { /* même bloc que ci-dessous */ } }
:root[data-theme="dark"] {
  --bg:#0B0D12; --surface:#12151C; --surface-2:#191D26; --border:#242935; --border-strong:#343B4A;
  --text:#E8EAF0; --text-2:#A3AABA; --text-3:#7F8798;
  --accent:#F2A93B; --accent-fg:#1A1205; --accent-soft:rgba(242,169,59,.14); --focus:#F2A93B;
  --ok:#3DD68C; --ok-soft:rgba(61,214,140,.13);
  --maybe:#7AB2FF; --maybe-soft:rgba(122,178,255,.13);
  --none:#8E95A5; --none-soft:rgba(142,149,165,.12);
  --danger:#FF7A6E; --danger-soft:rgba(255,122,110,.13);
  --shadow:0 1px 0 rgba(255,255,255,.03) inset,0 8px 24px rgba(0,0,0,.4);
}
@media (prefers-reduced-motion: reduce){ *{animation:none!important;transition:none!important} }
:focus-visible { outline:2px solid var(--focus); outline-offset:2px }
```
- Bouton de thème dans la barre du haut, mémorisé dans `localStorage` à l'intérieur d'un `try/catch`.
- Suppression de `.bg-glow` et de `backdrop-filter`.

**Typographie**
- Inter (texte) et JetBrains Mono (valeurs), hébergées en local dans `/static/fonts`, sans Google Fonts puisque l'outil tourne en LAN.
- Tailles : 12, 13, 14, 16, 20, 28 et 40 px.
- Graisses : 400, 500 et 600 ; 700 seulement pour le nom sur la fiche.
- `tabular-nums` pour les compteurs et les durées.
- Petites capitales seulement pour les en-têtes de section (12 px, espacement 0,06em).

**Accessibilité (liste à cocher)**
- [ ] Types d'entrée : `fieldset` avec boutons radio, ou `role="radio"` avec `aria-checked` et navigation aux flèches.
- [ ] Onglets : `tablist`, `tab`, `tabpanel`, `aria-selected`, flèches gauche et droite.
- [ ] `<progress>` et une zone `aria-live="polite"` qui annonce une seule fois le bilan final.
- [ ] Zones tactiles d'au moins 44 px ; icônes SVG `aria-hidden`, sans emoji.
- [ ] Graphe et carte doublés par une liste textuelle.
- [ ] Liens externes : icône ↗ et texte « (nouvel onglet) » pour les lecteurs d'écran.

### 4.6 Étapes (sans casser « Mes comptes »)
0. **Filet de sécurité.**
   - Test qui vérifie que `comptes.html` contient bien les éléments dont `comptes.js` dépend : `g-status`, `g-connected`, `g-who`, `g-logout`, `g-form`, `g-login`, `g-token`, `g-submit`, `g-error`, `key-list`, `key-tpl`, `data-method="firefox|manual"`, `ol.steps[data-method]`.
   - Captures Playwright de référence de `/comptes`, dans les deux thèmes.
1. **Séparer la feuille de style.**
   - `base.css` : variables, remise à zéro, barre du haut, boutons, onglets, messages.
   - `comptes.css` : règles `.accounts`, `.acc-*`, `.steps`, `.key-*`, `.acc-form`, recopiées telles quelles.
   - `comptes.html` charge les deux avec `?v=`. Son HTML et son JS ne changent pas, sauf le nom de la marque.
2. **Tokens et thèmes.** Nouvelles variables avec alias des anciens noms, bouton de thème, suppression des effets de flou.
3. **Accueil.** Barre avec sélecteur de type intégré, détection affichée sous la barre, cartes de types. La logique d'`app.js` ne change pas : `state`, `search()`, `handle()` et `/api/search/stream` restent tels quels.
4. **Résultats.**
   - `render()` découpé en `renderHeader`, `renderSheet` (reprend `buildProfile`), `renderAccounts`, `renderSide` et `renderTechDetails`.
   - Le regroupement réutilise `bucket()` et `levelRank()` ; la preuve vient de `confirmation` / `via`.
   - Possibles repliés ; sans-réponse dans `renderUnknownGroups`.
5. **Vues par type.** Infra (après les tâches 3-02 à 3-05), puis Chronologie, Carte et Graphe. Un commit par vue.
6. **Fusion de l'image.** `image.html` redirige vers `/?type=image`. La sortie d'`image.js` s'affiche dans les onglets Fiche, Carte et Chronologie.
7. **Mobile, accessibilité et raccourcis.** Raccourcis `/`, `Ctrl+K`, `j`/`k`, `Échap` et `e`. Aucun défilement horizontal à 360 px.
8. **Renommage.**
   - `<title>`, logo, favicon, README, service docker-compose ;
   - préfixe des clés `localStorage`, avec migration des anciennes ;
   - mise à jour de `CLAUDE.md`, qui cite encore ignorant et une partie du périmètre v2 ;
   - le dépôt peut garder son nom au début.

Après chaque étape : `pytest -q` et comparaison avec les captures de `/comptes`.

---

## 5. Noms proposés et recommandation

Les noms ont été vérifiés par recherche web le 2026-12-01 (« nom + OSINT », « nom + OSINT github ») : aucun outil OSINT existant n'a été trouvé pour ces 8 noms.

| Nom | Pourquoi ce nom |
|---|---|
| **Lueur** | Une faible lumière qui révèle ce qui reste visible : c'est exactement ce que l'outil montre de soi. S'accorde avec la palette ambre et le logo en point lumineux. |
| **Fanal** | Le feu d'un phare ou d'un navire. Court (5 lettres), rare, se prononce de la même façon en français et en anglais. |
| **Sillage** | La trace qu'on laisse derrière soi en ligne : l'empreinte numérique. |
| **Lanterne** | On la tient à la main pour avancer pas à pas, comme les pivots successifs. |
| **Luciole** | Une petite lumière dans le noir, facile à retenir, avec une mascotte possible. |
| **Faisceau** | Un rayon dirigé, et aussi un « faisceau d'indices » : rappelle la confirmation par plusieurs sources. |
| **Lucarne** | Une ouverture sur ce qui est public, sans entrer dans la maison : l'esprit légal de l'outil. |
| **Balise** | Un repère lumineux, mais le mot désigne aussi une balise HTML, ce qui gêne la recherche. |

**Noms écartés parce qu'un outil proche existe déjà** :
- **Glint** : outil OSINT sur Codeberg ;
- **Pharos / Phare** : tableau de bord pharos-ai ;
- **Vigie** : « La Vigie », annuaire de ressources OSINT ;
- **Lumen** : confusion avec Lumen Database et l'opérateur Lumen.

**Recommandation : Lueur.**
- Court, rare et cohérent avec l'identité visuelle (ambre, point lumineux).
- Il porte la promesse de l'outil : « Ce qui reste visible de vous en ligne ».
- Replis, si le nom doit aussi marcher pour des anglophones : **Fanal**, puis **Sillage**.

**Avant d'adopter le nom**, il reste à vérifier directement la disponibilité sur GitHub, PyPI et Docker Hub, ainsi que les noms de domaine (`.fr`, `.app`, `.dev`). La recherche web faite ici est limitée.

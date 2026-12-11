# Corrections de l’audit d’interface

## Points prioritaires

| Nº | État | Correction et fichiers |
| --- | --- | --- |
| 1 | Fait | Un seul centre d’intérêt suffit à générer la bio. L’API vérifie la forme des champs conservés et l’interface affiche les erreurs près du bouton. `persona_gen.py`, `persona_routes.py`, `personas.js`. |
| 2 | Fait | Le masque partagé couvre les pseudos, les noms affichés, les URL de profil et leurs occurrences dans les textes, les clés de relecture et les liens encodés. Les exports du dossier, les journaux joints et l’aperçu IA utilisent aussi ce contexte. `redaction.js`, `evidence.js`, `ai.js`. |
| 3 | Fait | « Nouvelle analyse » demande toujours une confirmation, y compris si le dossier ne contient qu’une note. Elle efface les cartes, le cas, le commanditaire et les autres champs après la réponse positive du serveur. L’historique reste consultable. En cas d’échec, le dossier local est conservé. `search.js`, `evidence.js`. |
| 4 | Fait | Le serveur garde la saisie avec le mot-clé, le type forcé ou automatique, le mode et la sélection de sources. Les anciennes lignes restent relançables avec les seuls paramètres enregistrés à l’époque. `main.py`, `store.py`, `historique.js`, `main.js`. |
| 5 | Fait | L’API refuse les cibles ou types différents et les doublons. L’interface propose par défaut deux recherches de la même cible quand elles existent et signale les différences de périmètre. `evidence_routes.py`, `historique.js`. |
| 6 | Fait | L’Historique paginé rouvre les résultats conservés sur le serveur et indique quand les résultats complets sont indisponibles. `historique.html`, `historique.js`. |
| 7 | Fait | Le lien utilise l’identifiant de la ligne. Le formulaire prérempli attend un clic sur « Analyser ». L’aperçu de détection transmet la cible par POST. Les anciens liens directs gardent leur fonctionnement. `historique.js`, `main.js`, `core.js`, `main.py`. |
| 8 | Fait | Le filtre couvre les données détaillées et imbriquées, les motifs et les notes de relecture. `render.js`. |
| 9 | Fait | « Annuler » et le statut apparaissent dès le lancement. Le flux distingue annulation, interruption et fin normale. `index.html`, `search.js`. |
| 10 | Fait | Les sources d’IP publiques sont écartées pour les adresses à usage spécial. Les cartes et le journal portent le statut « non applicable », sans fausser les mesures de santé ni les comparaisons. `runner.py`, `audit.py`, `observations.py`, `store.py`, `search.js`, `render.js`. |
| 11 | Fait | Le catalogue reste visible pendant une panne de la route de santé. Un message et un bouton de réessai distinguent la panne de l’absence de mesures. `modules.html`, `modules.js`. |
| 12 | Fait | L’état d’attente SearXNG est visible. Le formulaire et « Construire » restent utilisables. L’annulation interrompt aussi l’attente côté serveur. `dork_routes.py`, `dorks.html`, `dorks.js`. |
| 13 | Fait | L’analyse efface l’ancien aperçu et explique en français l’absence de source, de fichier lisible ou de format pris en charge. `imint.py`, `image.js`, `search.js`. |
| 14 | Fait | Une clé enregistrée est affichée comme non vérifiée jusqu’au test. GitHub peut être testé sur demande, sans débit du quota primaire. L’attestation reste affichée pendant la consultation de la page. Pour AbuseIPDB et OTX, l’état reste non vérifié faute de mécanisme de test dont l’absence de débit a été établie. La carte IA valide les champs requis en français. `main.py`, `comptes.html`, `comptes.js`, `ai.js`. |
| 15 | Fait | Les mentions détaillent le stockage et l’effacement des notes, relectures, comparaisons, preuves et empreintes d’images, ainsi que l’envoi à l’IA et le fonctionnement du serveur MCP. `mentions-legales.html`, `legal.js`. |

## Autres constats

| Constat | État et décision |
| --- | --- |
| Rapport et `postMessage` | Fait. Le message provenait de l’injection d’axe, sur l’origine opaque du cadre. L’audit analyse le document principal et une copie de l’aperçu. Le cadre conserve son isolation. `rapport.js`, `report.js`, `scripts/audit_ui.py`. |
| Journal du persona | Fait. La nouvelle ligne s’affiche dans le journal ouvert, avec retour du focus au champ et annonce de succès. `personas.js`. |
| Saisies très longues | Fait. Limites côté serveur pour la cible, la liste des modules et les clés. `main.py`. |
| Détection et mode avancé | Fait. Erreurs de saisie visibles, champ vide signalé et portée du mode avancé explicitée dans l’aide. `index.html`, `core.js`, `search.js`. |
| Archive Obsidian | Fait par clarification. Le bouton indique que les notes individuelles sont consacrées aux comptes. Les autres renseignements disponibles figurent dans l’index. `index.html`. |
| Assistant IA sans configuration | Fait. L’état vide mène directement à la carte Assistant IA. `ai.js`. |
| Types de cibles Dorks | Fait par clarification. Le constructeur affiche les cinq types pris en charge. `dorks.html`. |
| Boîte à outils | Fait. La cible active et les liens qui la transmettent sont identifiés. `outils.html`, `outils.js`. |
| Google indisponible | Fait. Le message d’état remplace les instructions et le formulaire lorsque GHunt manque sur l’instance. `comptes.html`, `comptes.js`. |
| Connexion | Fait. Le lien d’évitement précède les champs dans le parcours clavier. Le thème est modifiable sur la page. `connexion.html`, `connexion.js`. |
| Confirmation d’effacement complet | Fait. La confirmation inclut notamment les personas, les preuves, le journal IA et les empreintes d’images. `legal.js`. |
| Contact de l’hébergeur | À renseigner par l’exploitant. Aucune coordonnée d’instance autorisée n’a été fournie. |
| Synthèse de couverture des recherches de pseudo | Partiel. Le statut des sources inapplicables est distinct et le catalogue distingue une panne de mesures. Une mesure de couverture exploitable pour les pseudos demande une définition par source et des essais dédiés. |
| Aperçu préalable de tous les exports | Non fait. L’expurgation est couverte par les tests de formats. Un nouvel écran d’aperçu est un parcours distinct. |
| Redéclarations JavaScript intermittentes | Non reproduites dans les parcours de régression. L’audit initial ne donnait pas de reproduction stable. |

## Idées de fonction

- Fait pour la découverte des raccourcis clavier existants sur l’Enquête. `index.html`.
- Fait pour la navigation clavier entre fiches dans Enquête et Rapport. Avec le focus sur une fiche, J/K ou les flèches déplacent le focus et Entrée ouvre ses détails. L’aide affiche les raccourcis.
- Fait pour la chronologie et le graphe multi-cibles du dossier. La chronologie indique la précision des dates conservées et permet de filtrer, trier et exporter la sélection en CSV, PDF et Markdown. Le graphe associe les cibles par indice partagé et propose une liste de fiches accessible au clavier.
- Fait depuis cet audit pour l’import d’archives, les dossiers nommés et la conservation serveur des résultats complets.

## Maintenance des moteurs

Au 10 décembre 2026, le dernier commit de Maigret date du 10 décembre 2026 et 18 tickets sont ouverts. Holehe n’a pas reçu de commit depuis le 10 septembre 2024 et compte 73 tickets ouverts. Ignorant n’a pas reçu de commit depuis le 29 décembre 2023 et compte 47 tickets ouverts. Holehe reste écarté par le projet. Ignorant reste peu fiable d’après les essais précédents consignés dans `CLAUDE.md`. Aucun essai en ligne de ces moteurs n’a été effectué pour cet audit. [Maigret](https://github.com/soxoj/maigret) · [Holehe](https://github.com/megadose/holehe) · [Ignorant](https://github.com/megadose/ignorant)

## Vérification

Régressions hors ligne dans `tests/test_ui_audit_regressions.py`, `tests/test_export_redaction.py` et `tests/test_evidence_js.py`. Les parcours Playwright utilisent des données fictives et des réponses locales ou simulées.

- `/home/node/projets/pandite/.venv/bin/python -m pytest -q` réussi. 774 tests réussis, 1 ignoré, 77 désélectionnés et un avertissement de dépréciation Starlette.
- Axe-core sur `http://localhost:3107`, bureau et mobile. 0 violation sur les 10 écrans du script dans chaque format. 0 violation et aucun avertissement `postMessage` sur l’aperçu enrichi testé séparément.
- Recherche à froid de l’adresse réservée `192.0.2.10`. 12 sources non applicables, 0,01 s mesurée par le serveur et environ 85 ms pour la réponse HTTP complète.
- `node --check` sur tous les scripts de l’interface et `git diff --check` réussis. Les références aux 18 scripts modifiés sont versionnées.
- Serveur d’audit arrêté. Base de test temporaire en dehors du dossier `data/`.

### Analyse du dossier

- Les tests hors ligne vérifient les dates et leur précision, les filtres et le tri, les exports, les indices du graphe et l’ouverture des fiches de l’historique.
- `pytest -q` a réussi avec 813 tests réussis, 1 ignoré, 78 désélectionnés et un avertissement Starlette. `node --check` a réussi.
- Axe-core donne 0 violation sur les 10 écrans, au bureau et sur mobile. Le rapport rempli et les fiches ouvertes ont aussi été audités avec des données fictives.

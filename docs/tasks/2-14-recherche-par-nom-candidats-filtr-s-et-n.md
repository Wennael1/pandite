# Plan 2, tâche 14 [nom] — Recherche par nom : candidats filtrés et notés (GitHub, Bluesky, Mastodon, Keybase, ORCID) et vue Candidats

## Pourquoi
L'entrée nom ne fait aujourd'hui aucune requête. Les API publiques mesurées renvoient massivement des homonymes et des imposteurs (4 « Linus Torvalds » sur 5 sur GitHub). Il faut un filtre strict, un score, un plafond « possible » et une présentation qui ne noie pas la page.

## Comment
Compléter app/core/names.py (amorcé en tâche 5) :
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

## Critères d'acceptation
Tests :
- les 4 imposteurs Torvalds restent « possible » ;
- « Jean » ne correspond pas exactement à « Jean-Luc » ;
- « Zorbak Quilmendre » donne 0 candidat (live).
Live : « Linus Torvalds » donne torvalds (GitHub) et torvalds@social.kernel.org dans le top 3, en 12 s ou moins. « Jean Dupont » sans mot-clé affiche le bandeau, avec au plus 10 cartes dépliées. 0 confirmé pour toute recherche par nom. Le bench email ne change pas.

---
Contexte : lire docs/HANDOFF.md, CLAUDE.md et docs/PLAN_DEBAT_2.md. Un commit par tâche, `pytest -q` vert, `scripts.eval_tp` et `scripts.bench` avant/après.

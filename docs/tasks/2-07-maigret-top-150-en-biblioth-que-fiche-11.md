# Plan 2, tâche 7 [pseudo] — Maigret top 150 en bibliothèque (fiche 11), avec liste noire apprise sur pseudo inventé

## Pourquoi
En mode simple, seul WhatsMyName tourne, sur 43 sites et sans données de profil. Maigret top 150 a été mesuré à 0 CLAIMED sur un pseudo inventé en 32 s, et il fournit fullname, bio et image.

## Comment
Nouveau fichier app/modules/maigret_mod.py :
- maigret.checking.maigret(timeout=8, max_connections=30, retries=1, is_parsing_enabled=True), top=150 et 500 en mode avancé ;
- lancé EN PARALLÈLE de wmn dans la vague 1 ;
- liste noire de départ {Fredmiranda, Coderwall, FilmWeb, RubyGems}, enrichie par site_health de store.py grâce à un test périodique sur un pseudo inventé (pas à chaque recherche) ;
- un CLAIMED est rejeté si url_user ne contient pas le pseudo ;
- une carte par CLAIMED, et un seul résumé pour les UNKNOWN et AVAILABLE ;
- socid alimente data.fullname, bio et image pour les tâches 5 et 6.
Un CLAIMED seul donne « possible ». Avec wmn sur le même domaine, il donne « probable » (règle b). « Confirmé » exige une preuve de lien.

## Critères d'acceptation
Banc : pseudo inventé = 0 CLAIMED retenu (obligatoire avant activation). nickb_1 donne X et TikTok avec image. La durée de la recherche pseudo augmente de 15 s ou moins (parallèle), avec un total de 90 s ou moins. Le nombre de possibles sur nickc99 n'augmente pas de plus de 10 (fiche 00). Les témoins d'eval_tp restent à 0.

---
Contexte : lire docs/HANDOFF.md, CLAUDE.md et docs/PLAN_DEBAT_2.md. Un commit par tâche, `pytest -q` vert, `scripts.eval_tp` et `scripts.bench` avant/après.

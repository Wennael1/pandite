# Plan 2, tâche 6 [pseudo] — Comparaison d'avatars dHash (fiche 12) comme preuve de lien

## Pourquoi
Dans le cas oldnick42, le lien entre TikTok/X nickb_1 et SoundCloud NickB repose sur le même avatar. La séparation mesurée est nette : 0-1/64 pour un même avatar, 32-40/64 pour des avatars différents.

## Comment
Nouveau fichier app/core/avatars.py : téléchargement plafonné à 2 Mo, dHash 64 bits avec Pillow (déjà installé, aucune dépendance), cache SQLite par URL.
Passe d'enquête après la tâche 5 : comparer tous les comptes qui ont data.image, avec un seuil de distance de 4 ou moins.
Exclusion des avatars par défaut ou génériques : hash servi pour un pseudo inventé, ou commun à 3 pseudos sans lien ou plus (liste calibrée en live et stockée).
Le résultat data.same_avatar_as alimente la règle (g) de la tâche 2. app.js affiche les vignettes côte à côte dans la fiche personne. Rattacher à docs/tasks/12.

## Critères d'acceptation
Tests hors ligne : paires enregistrées à une distance de 1 ou moins, non-paires à 30 ou plus, avatar par défaut exclu. eval_tp start nickb_1 : TikTok, X et SoundCloud NickB reliés, au moins 3/8 attendus trouvés dont au moins 2 confirmés. Pseudos inventés : 0 lien d'avatar. Le passage prend 5 s ou moins pour 10 avatars.

---
Contexte : lire docs/HANDOFF.md, CLAUDE.md et docs/PLAN_DEBAT_2.md. Un commit par tâche, `pytest -q` vert, `scripts.eval_tp` et `scripts.bench` avant/après.

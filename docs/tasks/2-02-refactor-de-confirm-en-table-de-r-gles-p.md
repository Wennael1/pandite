# Plan 2, tâche 2 [commun] — Refactor de confirm() en table de règles par origine, et règles de la recherche par pseudo

## Pourquoi
P5, D10, N4 et TEL-08 modifient tous confirm(). Sans refactor préalable, on aura des conflits et des règles divergentes. Pour un pseudo de départ, rien ne permet aujourd'hui de monter en « confirmé » sur une preuve de lien, ni d'empêcher les devinettes de monter.

## Comment
Dans app/core/investigation.py, transformer confirm() en liste ordonnée de règles (fonction, niveau, raison, origines concernées), avec la docstring à jour. Les règles email existantes ne changent pas : leurs tests restent identiques.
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

## Critères d'acceptation
Un test par règle et par plafond (au moins 12 tests), plus un test « pseudo inventé, Result synthétiques bruités : 0 confirmé ». scripts.bench sur l'email de référence donne exactement les mêmes niveaux qu'avant (diff vide sur la colonne niveau). eval_tp ne varie pas. pytest -q est vert.

---
Contexte : lire docs/HANDOFF.md, CLAUDE.md et docs/PLAN_DEBAT_2.md. Un commit par tâche, `pytest -q` vert, `scripts.eval_tp` et `scripts.bench` avant/après.

# Plan 2, tâche 4 [pseudo] — Client Wayback partagé, module wayback pour le pseudo (renommages, comptes supprimés), Reddit « bloqué », résultats tardifs

## Pourquoi
C'est la seule voie mesurée qui retrouve @newnick42 sans deviner : la capture TikTok de @oldnick42 contient uniqueId=newnick42. Elle donne aussi Reddit Xx_EXEMPLE99_xX supprimé et nickb_1 sur Reddit, bloqué en direct (403). Le CDX prend jusqu'à 20-40 s : il faut un budget global et des résultats tardifs.

## Comment
Nouveau fichier app/core/wayback.py : cdx() et snapshot(id_). Sémaphore global 4, timeout 30 s avec 1 relance, cache SQLite de 7 jours et quota dans store.py. Un timeout donne « inconnu », jamais « absent ». Seuls les statuts 200 sont retenus.
Nouveau module app/modules/wayback.py (USERNAME, lancé aussi sur les pivots forts). Gabarits tiktok.com/@{u}*, reddit.com/user/{u}*, x.com/{u}*, instagram.com/{u}*, 9gag.com/u/{u}*, trello.com/{u}*, avec collapse=urlkey et limit=20.
TikTok : lire 1 ou 2 captures et extraire uniqueId, nickname, signature et avatarLarger. Si uniqueId diffère du pseudo et que l'oEmbed live du uniqueId répond 200 : Pivot(USERNAME, uniqueId, strong=True, domain=tiktok.com) et data.renamed_from.
Résultat : category=account, data.archived=True, snapshot_url, libellé « existait le JJ/MM/AAAA ». La bio et l'avatar de la capture passent dans profile_text.
Dans wmn.py et status.py : un 403 Reddit reconnu par un marqueur HTML stable (pas par la taille) donne status_detail=blocked.
Dans le runner, budget de temps global par recherche. Les tâches longues sont publiées en flux comme résultats tardifs, avec l'état « en cours » ou « incomplet » dans app.js. La fin de la vague 1 n'attend pas Wayback.

## Critères d'acceptation
Test hors ligne sur la capture TikTok enregistrée : pivot fort newnick42 avec domain=tiktok.com. eval_tp :
- oldnick42 : newnick42 (TikTok) passe en confirmé, rappel au moins 1/8 (0 aujourd'hui) ;
- start Xx_EXEMPLE99_xX : Reddit archivé trouvé et persona.b@example.com en pivot email, via la tâche 3 ;
- start nickb_1 : Reddit archivé trouvé ;
- pseudos inventés : 0 résultat Wayback, 0 confirmé.
Premiers résultats d'une recherche pseudo en 30 s ou moins comme aujourd'hui, total 90 s ou moins, et état « incomplet » affiché si le CDX expire. Le bench email ne change pas.

---
Contexte : lire docs/HANDOFF.md, CLAUDE.md et docs/PLAN_DEBAT_2.md. Un commit par tâche, `pytest -q` vert, `scripts.eval_tp` et `scripts.bench` avant/après.

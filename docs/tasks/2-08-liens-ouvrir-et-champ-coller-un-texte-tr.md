# Plan 2, tâche 8 [pseudo] — Liens à ouvrir et champ « coller un texte trouvé » (9GAG, commentaires, avis)

## Pourquoi
9GAG coupe les clients non-navigateur. Imiter l'empreinte TLS serait un contournement : c'est refusé. Les sources manuelles du TP (bio 9GAG, commentaire TikTok, avis Google Maps) doivent pouvoir réalimenter la chaîne.

## Comment
Pour une entrée pseudo, ajouter des liens category=link (9gag.com/u/{u}, recherche du pseudo sur les moteurs). Dans app.js, un champ « Coller un texte trouvé » sur chaque lien. Il appelle un endpoint qui passe le texte dans profile_text et relance les pivots extraits, marqués source=utilisateur, sur les vagues pseudo et email.
La décision « pas de curl_cffi impersonate » est consignée dans CLAUDE.md : aucun module ne l'utilise.

## Critères d'acceptation
Test hors ligne : coller 'AKA Xx_EXEMPLE99_xX' relance le pseudo. Test live via eval_tp : avec un texte collé simulé, nickc99 donne Reddit archivé et persona.b@example.com, soit au moins 2/5 attendus (0 aujourd'hui). Aucune requête vers 9gag.com n'est faite par l'outil (test). grep impersonate dans app/ ne renvoie rien.

---
Contexte : lire docs/HANDOFF.md, CLAUDE.md et docs/PLAN_DEBAT_2.md. Un commit par tâche, `pytest -q` vert, `scripts.eval_tp` et `scripts.bench` avant/après.

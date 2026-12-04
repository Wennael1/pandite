# Tâche 0 (priorité) — Trop de comptes « possibles » sur une adresse très utilisée

## Constat (banc du 2026-11-30)
test@gmail.com -> 671 résultats dont 543 « possibles » : user_scanner (un « inscrit » par site) + xposedornot
(un compte par site touché par une fuite). La page devient illisible pour une adresse réelle très utilisée.

## Comment
- xposedornot : ne créer un compte « fuite » que s'il est corroboré par une autre source liée à l'email
  (user_scanner, github_email…) ; sinon le garder uniquement dans le résultat info « Fuites (noms) ».
  Implémentation possible : marquer ces résultats `data._needs_support=True` et, dans `confirm()`,
  les retirer (ou les passer en `category="info"`) s'ils restent sans soutien.
- Interface : dans l'onglet Possibles, regrouper par module (repli comme les sans-réponse) au-delà de 20.

## Critères
- test@gmail.com : possibles < 120, confirmés inchangés ou en hausse.
- Adresse inventée : 0 trouvé. Tests hors ligne pour la règle de corroboration.


---
Contexte : lire docs/HANDOFF.md et CLAUDE.md. Un commit par tâche, `pytest -q` vert, banc `scripts.bench` avant/après.

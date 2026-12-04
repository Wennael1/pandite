# Tâche 11 — Module Maigret (top 150) avec extraction de profil et garde-fous anti-faux-positifs

## Pourquoi
C'est le plus gros gain de couverture pour un pseudo (5 203 sites actifs contre 43 pour WMN), avec les données de profil (nom, lieu, liens) via socid-extractor. En revanche, les résultats sont instables d'un passage à l'autre et un faux positif est connu (Fredmiranda), d'où les garde-fous.

## Comment
app/modules/maigret_mod.py, inputs={USERNAME}, timeout 45 s. Base chargée une fois avec MaigretDatabase().load_from_path(<pkg>/resources/data.json). Appel : from maigret.checking import maigret as search, avec top 150 disabled=False, timeout=8, retries=1, max_connections=30, is_parsing_enabled=True. Seuls les CLAIMED donnent une carte ; AVAILABLE et UNKNOWN sont résumés dans un seul Result. Rejet de tout CLAIMED dont url_user ne contient pas le pseudo, liste noire initiale {Fredmiranda}. ids_data est normalisé dans data (fullname, location, bio, image, links). Les liens déclarés d'un compte déjà confirmé deviennent des pivots forts ; ailleurs, ce sont de simples infos. Une analyse ciblée de Linktree s'ajoute si un tel lien apparaît. Lancement en vague 2 pour les pivots forts et pour une recherche par pseudo ; jamais pour le pivot faible du début d'adresse. Un CLAIMED maigret ne soutient un WMN que si les pseudos sont égaux, et ne fait pas dépasser « possible » à un pivot faible. Module maigret_all désactivé par défaut. try/finally d'annulation (tâche 2).

## Critères d'acceptation
Pseudo inventé (14 caractères aléatoires) : 0 carte trouvée. beaulebens : au moins 10 CLAIMED, dont Keybase ou GitHub avec fullname='Beau Lebens' ou un lieu dans data. Durée du module < 40 s. Sonde de latence de boucle pendant maigret : max < 1 s. Recherche par pseudo complète : aucune carte UNKNOWN individuelle de maigret.

---
Contexte : lire docs/HANDOFF.md et CLAUDE.md. Un commit par tâche, `pytest -q` vert, banc `scripts.bench` avant/après.

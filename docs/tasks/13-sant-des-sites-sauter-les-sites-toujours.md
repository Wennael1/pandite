# Tâche 13 — Santé des sites : sauter les sites toujours cassés et témoin négatif sur les sites qui disent « trouvé »

## Pourquoi
Environ 75 inconnus reviennent à l'identique d'une recherche à l'autre (Alza 403, Etsy WAF, sites en ConnectError) et rallongent les recherches de 10 à 15 s. Aucun mécanisme ne détecte un site qui répond « trouvé » pour n'importe quoi (signature périmée), alors que c'est la source principale de faux positifs.

## Comment
app/core/health.py, sur la table site_health (tâche 9), pour user_scanner, wmn et maigret. Après 3 inconnus consécutifs sur au moins 2 recherches distinctes, le site est sauté pendant 24 h, avec un seul essai de contrôle par jour, et réactivé dès qu'il répond oui ou non. Les sites sautés sont listés sur une ligne « N sites non vérifiables depuis ce serveur ». Témoin négatif, en tâche de fond, au plus une fois par 24 h et par site, seulement pour les sites qui viennent de répondre « trouvé » : pseudo aléatoire de 14 caractères, ou email aléatoire sur un domaine inexistant réservé (example.invalid ou un domaine contrôlé, pas @gmail.com). Si le témoin répond trouvé, le site est marqué non fiable et ses trouvés sont rétrogradés en possible, avec la raison « site non fiable ». Pas de balayage complet au démarrage.

## Critères d'acceptation
Test hors ligne : un site factice qui répond toujours « trouvé » est marqué non fiable après un témoin, et ses résultats passent en possible. Un site factice inconnu 3 fois sur 2 recherches est sauté, puis réactivé après une réponse « non ». Banc persona.a à la 3e exécution : au plus 25 inconnus au total et durée réduite d'au moins 5 s par rapport à la 1re exécution. Adresse inventée : 0 trouvé.

---
Contexte : lire docs/HANDOFF.md et CLAUDE.md. Un commit par tâche, `pytest -q` vert, banc `scripts.bench` avant/après.

# Tâche 14 — Réglages mesurés : règle de collision des pseudos, pivots lancés plus tôt, délais, Dockerfile

## Pourquoi
Ces réglages ne valent qu'avec les correctifs précédents et une mesure proche de la prod. Le réseau de dev Windows (WinError 10054, connexions de 11 s) et le coût de load_verify_locations, propre à la version d'OpenSSL et de Python, faussent les constantes.

## Comment
Écrire un Dockerfile Debian avec Python 3.13, les deux venvs et GHunt, et y lancer scripts/bench.py comme référence. Règle de collision : après la vague 2, un pivot trouvé sur au moins X % des sites vérifiables (X calibré sur beaulebens, beau et un pseudo inventé, via WMN et maigret) devient « pseudo courant » : ses résultats passent en possible et sont repliés, sauf sur son domaine d'origine. Lancer les pivots forts dès la fin de gravatar et ghunt, sans attendre user_scanner (variante simple, sans file dynamique). Ensuite seulement, d'après les mesures : CONCURRENCY 40 -> 100, DEADLINE 45 -> 30, REQUEST_TIMEOUT de WMN inchangé sauf si la mesure en prod montre un gain sans perte.

## Critères d'acceptation
La recherche 'beau' en relance de pivot est classée pseudo courant, alors que beaulebens ne l'est pas. Banc dans le conteneur : persona.a durée < 25 s, au plus 10 inconnus dus à un timeout ; beau@, X, GitHub et Gravatar confirmés ; adresse inventée, 0 confirmé et 0 possible. Le nombre de « non » de user_scanner ne baisse pas de plus de 5 % par rapport à la configuration précédente.

---
Contexte : lire docs/HANDOFF.md et CLAUDE.md. Un commit par tâche, `pytest -q` vert, banc `scripts.bench` avant/après.

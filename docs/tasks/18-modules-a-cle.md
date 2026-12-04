# Tâche 18 — Modules à clé du visiteur (VirusTotal, AbuseIPDB, GreyNoise, Telegram)

- Clés déjà saisissables dans « Mes comptes » (app/core/sessions.py KEYS) ; lire via `current_session().key(name)`.
- Sans clé : Result exists=None, status_detail="action_required", url="/comptes".
- VirusTotal (domaine/IP), AbuseIPDB et GreyNoise Community (IP) : category="info", quotas via store.take_quota.
- Telegram (numéro -> compte) : nécessite un compte Telegram du visiteur (api_id/api_hash + session) ; à faire
  seulement si le propriétaire le confirme.
- Tester chaque API pour de vrai avant intégration (ne pas inventer les formats).


---
Contexte : lire docs/HANDOFF.md et CLAUDE.md. Un commit par tâche, `pytest -q` vert, banc `scripts.bench` avant/après.

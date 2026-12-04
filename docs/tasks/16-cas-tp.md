# Tâche 16 — Retrouver les cas de TP (rappel aujourd'hui 0/8 et 0/5)

Jeu de vérité : tests/fixtures/tp_cases.json ; mesure : `python -m scripts.eval_tp`.

## Capacités manquantes (mesurées le 2026-11-30)
1. **Wayback Machine** (CDX : `https://web.archive.org/cdx/search/cdx?url=<profil>&output=json&limit=5`) sur
   les URLs de profils candidates, y compris pour des comptes supprimés (TikTok @oldnick42 n'existe plus,
   Reddit Xx_EXEMPLE99_xX et un tableau Trello sont archivés). API lente (souvent > 40 s) :
   tâche de fond non bloquante, cache SQLite.
2. **Lecture des bios / descriptions** des profils trouvés (Maigret + socid-extractor, tâche 11) pour en
   extraire d'autres pseudos (« AKA … ») et les relancer comme pivots.
3. **Comparaison d'avatars** entre comptes trouvés (hash perceptuel, ex. imagehash) : « même avatar » = preuve
   de lien (TikTok/X/SoundCloud/Reddit de NickB).
4. **9GAG** absent de WhatsMyName et coupe les clients non navigateur (empreinte TLS) : vérifier via Maigret ou
   curl_cffi (déjà installé avec user-scanner, `impersonate="chrome"`).
5. Reddit : signature WhatsMyName périmée (toujours « ambigu ») ; utiliser `https://www.reddit.com/user/<u>/about.json`
   (à tester) ou Maigret.
6. Avis Google Maps du compte Google (menaient à X nickd) : la partie Maps de GHunt est cassée ; lecture
   de la page publique avec Playwright (accord du propriétaire requis).

## Critères
- oldnick42 : au moins TikTok nickb_1, X nickb_1, SoundCloud NickB via des pivots justifiés.
- nickc99 : 9GAG + Reddit (archive) + Trello (archive).
- Adresse/pseudo inventés : 0 confirmé.


---
Contexte : lire docs/HANDOFF.md et CLAUDE.md. Un commit par tâche, `pytest -q` vert, banc `scripts.bench` avant/après.

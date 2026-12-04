# Plan 2, tâche 5 [pseudo] — Lecteurs de profil normalisés (TikTok, SoundCloud, X best-effort, GitHub, Bluesky)

## Pourquoi
WhatsMyName ne dit que « existe ». Les avatars (tâche 6), les bios et le nom affiché viennent des profils. SoundCloud NickB donne full_name=Jean Exemple, le nom de la persona, et TikTok nickb_1 donne nickname NickB.

## Comment
Un fichier par site sous app/modules/ (profile_tiktok, profile_soundcloud, profile_x, profile_github, profile_bluesky), avec une sortie normalisée data={username, fullname, bio, image, links, location}. Ils sont lancés SEULEMENT sur les plateformes où un compte a déjà été trouvé (vague 2 bis).
- TikTok : JSON intégré (statusCode 0 = présent, 10221 = absent) et oEmbed author_name.
- SoundCloud : JSON d'hydratation (full_name, avatar_url passé de -large à -t500x500, city).
- X : api.fxtwitter.com, 1 relance. Un 404 ou un 403 donne « inconnu », source marquée instable.
- GitHub API et Bluesky getProfile.
Le texte passe par profile_text (tâche 3), et les AKA, liens et emails déclarés deviennent des pivots forts. Le nom affiché va dans la fiche personne et est comparé, via name_match (app/core/names.py, créé ici en version minimale), au nom recherché ou au contexte. Ce critère ne confirme jamais seul.
Mettre à jour CLAUDE.md : fxtwitter est un lecteur instable, jamais une preuve d'absence.

## Critères d'acceptation
Tests hors ligne sur les HTML et JSON enregistrés (TikTok newnick42, SoundCloud NickB, fxtwitter nickb_1). eval_tp start nickb_1 : TikTok et X avec image, fiche personne affichant « Jean Exemple ». Pseudos inventés : 0 lecture lancée, puisqu'aucun compte n'a été trouvé. Le surcoût d'une recherche pseudo est de 8 s ou moins. Aucun « absent » ne provient de fxtwitter (test).

---
Contexte : lire docs/HANDOFF.md, CLAUDE.md et docs/PLAN_DEBAT_2.md. Un commit par tâche, `pytest -q` vert, `scripts.eval_tp` et `scripts.bench` avant/après.

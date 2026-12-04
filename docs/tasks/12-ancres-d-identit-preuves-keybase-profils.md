# Tâche 12 — Ancres d'identité : preuves Keybase, profils GitHub, empreinte d'avatar et état « conflit »

## Pourquoi
Que deux sources donnent le même pseudo prouve qu'un compte existe, pas qu'il appartient à la cible. Les preuves Keybase (cryptographiques) et le hash Gravatar de l'avatar lient un compte à la personne quasiment sans faux positif. Un nom complet différent de l'ancre écarte les homonymes de pseudo.

## Comment
app/modules/profiles.py, version 1 réduite à deux API. Keybase user/lookup.json : les preuves twitter, github et site deviennent des Pivot(strong=True, domain), et le compte prouvé passe en « confirmé (preuve Keybase) ». GitHub /users/<login> : name, blog, location, twitter_username déclaré. Appelé seulement pour les comptes déjà trouvés ou les pivots forts, au plus 6 par enquête, avec cache.

Dans confirm() :
- extraire /avatar/([0-9a-f]{32}|[0-9a-f]{64}) de data.avatar, data.image et data.gravatar_url, en excluant les avatars par défaut ;
- hash égal à md5 ou sha256 de l'email cherché -> confirmé (même email) ;
- hash partagé entre deux comptes sans correspondance avec l'email -> ces deux comptes seulement sont liés ;
- ancres = noms des sources directes et confirmées ;
- profil dont le nom complet normalisé (au moins 2 mots, sans accents) diffère de l'ancre -> level 'conflit', jamais confirmé ;
- concordance de nom -> probable au maximum.

Logique propre à PANDITE, sans import de user_scanner.core.confidence.

## Critères d'acceptation
Tests hors ligne :
- un profil dont l'avatar a le hash md5 de l'email cherché est confirmé ;
- un profil nommé « Jean Martin » alors que l'ancre est « Beau Lebens » passe en conflit ;
- même nom sans autre preuve -> probable ;
- avatar par défaut ignoré.

Live : beaulebens, Keybase renvoie des preuves twitter et github qui confirment X et GitHub ; pseudo inventé -> 0 appel de profil.

---
Contexte : lire docs/HANDOFF.md et CLAUDE.md. Un commit par tâche, `pytest -q` vert, banc `scripts.bench` avant/après.

# Plan 2, tâche 13 [domaine] — Preuves croisées dans les deux sens (Mastodon verified_at, Bluesky _atproto, Keybase) et règles « propriétaire du domaine »

## Pourquoi
C'est la seule source de « confirmé » pour l'entrée domaine : des preuves publiées par le titulaire des deux côtés, re-vérifiées sur troyhunt.com et jvns.ca.

## Comment
Nouveau fichier app/modules/domain_proofs.py (DOMAIN, après site_contacts) :
(a) Mastodon : /api/v1/accounts/lookup?acct=, avec un champ dont verified_at n'est pas nul et qui pointe vers le domaine ;
(b) TXT _atproto.<handle> égal à resolveHandle (public.api.bsky.app) ;
(c) keybase.io/_/api/1.0/user/lookup.json?domain=&fields=basics,proofs_summary : chaque preuve donne un pivot fort, et les preuves dns listent les autres domaines.
La date de la preuve est affichée, avec rétrogradation si la création RDAP (tâche 11) est postérieure. Règles de domaine ajoutées à la table de confirm (tâche 2) :
- confirmé = preuve croisée, ou rel=me plus un second signal indépendant ;
- probable = lien sortant seul, email publié sur un domaine d'organisation, ancienne capture ;
- jamais compté = IP, ASN, CDN, sous-domaines.
Bloc « Identité prouvée » dans la fiche. Rattacher à la fiche 12.

## Critères d'acceptation
Tests hors ligne sur les JSON enregistrés. eval_tp domain_cases :
- troyhunt.com : au moins 3 confirmés (infosec.exchange, X ou GitHub via Keybase, Gravatar via la tâche 3) ;
- jvns.ca : au moins 3 confirmés (social.jvns.ca b0rk, bsky b0rk.jvns.ca, github jvns) ;
- example.com et le domaine inventé : 0 compte ;
- wikipedia.fr : 0 fiche personne.
Durée de 25 s ou moins hors Wayback.

---
Contexte : lire docs/HANDOFF.md, CLAUDE.md et docs/PLAN_DEBAT_2.md. Un commit par tâche, `pytest -q` vert, `scripts.eval_tp` et `scripts.bench` avant/après.

# Plan 2, tâche 12 [domaine] — site_contacts : security.txt, contact, about, mentions légales, et signaux DNS déjà collectés

## Pourquoi
Le site est la source la plus directe vers son propriétaire (rel=me, security.txt, meta author, mailto), et les TXT et CNAME récupérés par dns_mx sont ignorés.

## Comment
Nouveau fichier app/modules/site_contacts.py (DOMAIN), au plus 6 GET : security.txt, accepté seulement en text/plain avec une ligne Contact: ; /, /contact, /about et les pages légales choisies d'après les liens de l'accueil.
- Détection des soft-404 par comparaison avec une URL aléatoire.
- Emails : mailto et texte via profile_text.
- rel=me et liens profil hors partage, ce qui donne Pivot(USERNAME, strong, domain=plateforme). Les emails du domaine donnent Pivot(EMAIL, strong).
- meta author va dans data.name.
- Un 403 donne status_detail=blocked et un lien à ouvrir : AUCUN repli curl_cffi.
- Cache de 24 h.
Dans dns_mx.py :
- keybase-site-verification est marqué pour la tâche 13 ;
- CNAME www vers *.github.io donne un pivot fort ; vers netlify, vercel ou pages.dev un pivot faible ;
- SOA rname et DMARC rua passent par le filtre de la tâche 3 ;
- les services vérifiés sont affichés comme info.
Un lien sortant seul donne « probable » au mieux.

## Critères d'acceptation
Tests hors ligne sur le HTML enregistré :
- troyhunt.com/contact donne troy@troyhunt.com (pivot email) et infosec.exchange/@troyhunt ;
- jvns.ca donne Julia Evans, b0rk et github jvns ;
- sebsauvage.net : soft-404 ignoré, aucun faux email fédivers ;
- CNAME tania.netlify.app : pivot faible.
Live : troyhunt.com donne au moins 3 comptes en probable ou mieux en 25 s ou moins hors Wayback. example.com et le domaine inventé donnent 0 compte.

---
Contexte : lire docs/HANDOFF.md, CLAUDE.md et docs/PLAN_DEBAT_2.md. Un commit par tâche, `pytest -q` vert, `scripts.eval_tp` et `scripts.bench` avant/après.

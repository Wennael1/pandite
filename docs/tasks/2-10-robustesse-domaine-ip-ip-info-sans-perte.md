# Plan 2, tâche 10 [domaine] — Robustesse domaine/IP : ip_info sans perte et détection CDN, crt.sh avec repli certspotter

## Pourquoi
Bugs mesurés. Un timeout sur 1 IP sur 4 fait perdre les 4 (gather sans return_exceptions), et la ville de Cloudflare est affichée comme celle du propriétaire. crt.sh tombe souvent (ConnectError à 21 s, JSON invalide).

## Comment
Commit 1, ip_info.py :
- gather(return_exceptions=True), 1 relance sur timeout, repli ipinfo.io/<ip>/json ;
- dédoublonnage par ASN.
Commit 2 : table CDN_HOSTING_ASN (13335, 16509, 14618, 15169, 54113, 8075, 16276, 12876, 24940, 36459, plus 185.199.108-111.0/24) et motif org/isp. Dans ce cas : data.hosting, géolocalisation masquée, phrase « l'IP décrit l'hébergeur ».
Commit 3, crtsh.py : relance sur ConnectError ou réponse non JSON, timeout 30 s, repli api.certspotter.com/v1/issuances?…&expand=dns_names, data.source.
Tout reste en category=info, jamais compté. HackerTarget est reporté.

## Critères d'acceptation
Tests :
- mock où 1 IP sur 4 lève une exception : 3 résultats ;
- ASN 13335 : hosting=CDN ;
- mock crt.sh en erreur : résultats certspotter.
Live : troyhunt.com sans timeout ip_info, en 25 s ou moins hors Wayback. example.com et le domaine inventé donnent 0 compte.

---
Contexte : lire docs/HANDOFF.md, CLAUDE.md et docs/PLAN_DEBAT_2.md. Un commit par tâche, `pytest -q` vert, `scripts.eval_tp` et `scripts.bench` avant/après.

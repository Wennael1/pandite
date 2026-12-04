# Plan 2, tâche 11 [domaine] — RDAP en 2 sauts avec repli WHOIS, titulaire masqué, organisation ou personne (fiche 15)

## Pourquoi
Aucun RDAP ni WHOIS n'est fait aujourd'hui. Pour un .com, le titulaire n'est que chez le registrar. Il faut aussi distinguer une organisation (WIKIMEDIA FRANCE) d'une personne pour ne jamais produire une fausse fiche personne.

## Comment
Nouveau fichier app/modules/rdap.py (DOMAIN et IP), timeout 12 s par saut : rdap.org, puis links[rel=related] vers le registrar.
- La vCard est lue par rôle.
- redacted[] et les relais (Redacted for Privacy, contact.gandi.net, domain-contact.org, whoisprivacy, withheldforprivacy) sont marqués masqués.
- Événements création, expiration et modification ; liste des NS.
- Repli WHOIS port 43 via le refer de whois.iana.org (en cache). status_detail='network' si tout échoue, sans exception.
Un email en clair hors relais donne un Pivot(EMAIL, strong) vers la tâche 3. Le registrar et ses emails ne sont jamais des pivots. Un contact admin d'organisation n'est jamais un pivot automatique.
Un titulaire organisation donne data.owner_kind=organisation, et app.js affiche une fiche organisation, pas une fiche personne. Pour une IP : netname, org, pays, abuse. « Titulaire en clair » qualifie le domaine, pas un compte.

## Critères d'acceptation
Tests hors ligne sur les JSON enregistrés :
- wikipedia.fr donne une organisation et 0 fiche personne ;
- troyhunt.com donne un titulaire masqué, région QLD, sans nom affiché ;
- kernel.org donne org Linux Foundation, fn masqué.
Live : rdap en 3 s ou moins pour un .fr, repli WHOIS fonctionnel sur dentedreality.com.au. eval_tp domain_cases : wikipedia.fr donne 0 fiche personne, example.com 0 compte.

---
Contexte : lire docs/HANDOFF.md, CLAUDE.md et docs/PLAN_DEBAT_2.md. Un commit par tâche, `pytest -q` vert, `scripts.eval_tp` et `scripts.bench` avant/après.

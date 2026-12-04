# Plan 2, tâche 3 [commun] — profile_text.py et vague EMAIL depuis les pivots forts, pour toutes les entrées

## Pourquoi
Le parcours email, jugé bon, ne reçoit jamais les emails trouvés ailleurs (collect_pivots l.100 et vague 2 l.219 réservés à USERNAME). C'est le seul chemin automatique vers persona.b@example.com (bio Reddit archivée) et vers domaine -> email -> Gravatar (troy@troyhunt.com -> troyhunt).

## Comment
Nouveau fichier app/core/profile_text.py, avec des fonctions pures testées hors ligne :
- extract_emails : formes [at], (at), « at », [dot] ; identifiants fédivers @u@instance exclus ;
- extract_aka : motifs AKA, aka, alias, a.k.a. ;
- extract_handles ;
- extract_profile_links : URL de profil -> (plateforme, pseudo), en ignorant les liens de partage ;
- extract_phones : PhoneNumberMatcher leniency=VALID, avec exclusion des numéros d'exemple.
Dans investigation.py :
- collect_pivots accepte les Pivot(EMAIL) seulement si strong=True. Une adresse devinée n'est jamais acceptée.
- Sont exclues les adresses de rôle (abuse@, noc@, hostmaster@, postmaster@, privacy@) et les relais (contact.gandi.net, domain-contact.org, whoisprivacy, withheldforprivacy).
- 2 emails au plus, en plus des 4 pseudos de MAX_PIVOTS, et 2 sauts au maximum.
- La vague email relance modules_for(EMAIL) sauf dns_mx et crtsh. GHunt reste limité aux comptes de TP. tag() pose _pivot_type='email'.
- Une source directe sur un email pivot donne au mieux « probable » (raison « email publié sur X »), sauf si une règle de lien de la tâche 2 s'applique.
- Un nom affiché n'est relancé comme pseudo faible que s'il ressemble à un handle (sans espace).

## Critères d'acceptation
Tests hors ligne :
- 'Business inquiries : persona.b[at]example.com' donne l'email ;
- 'AKA Xx_EXEMPLE99_xX' donne un pivot fort ;
- un Pivot EMAIL faible n'est jamais relancé ;
- abuse@ et *@domain-contact.org sont filtrés ;
- sebsauvage@framapiaf.org n'est pas un email.
Test live (-m live) : un Result synthétique portant troy@troyhunt.com en pivot fort donne Gravatar troyhunt. Les témoins inventés d'eval_tp donnent toujours 0. Le bench email ne change pas (±10 % de durée).

---
Contexte : lire docs/HANDOFF.md, CLAUDE.md et docs/PLAN_DEBAT_2.md. Un commit par tâche, `pytest -q` vert, `scripts.eval_tp` et `scripts.bench` avant/après.

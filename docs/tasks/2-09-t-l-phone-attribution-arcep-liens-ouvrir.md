# Plan 2, tâche 9 [telephone] — Téléphone : attribution ARCEP, liens à ouvrir et bloc « Numéro »

## Pourquoi
phonenumbers déclare valides des numéros jamais attribués (398 sur 2 431 mesurés) et donne un opérateur faux pour les MVNO (0644660000 = Onoff, pas Transatel). Il n'y a aujourd'hui qu'un seul résultat brut, sans fiche.

## Comment
Nouveau fichier app/modules/phone_arcep.py (FR et DOM) : MAJNUM.csv et identifiants_CE.csv (extranet.arcep.fr/uploads), en latin-1 avec ';'. Téléchargement au plus une fois par semaine dans store.py ; en cas d'échec, l'ancienne copie est gardée et signalée.
- Recherche par plage de tranche.
- data : operateur_attributaire, code, date_attribution, territoire, attribue, virtuel (ONOF, TWIL, CLXN… = numéro d'application, pas « faux »).
- Libellés : « attributaire de la tranche, avant portabilité » et « non attribué selon l'ARCEP au JJ/MM ».
- Dans phone_info, carrier est renommé « opérateur d'origine (phonenumbers) ».
Nouveau fichier app/modules/phone_links.py, sur le modèle de name_links (aucune requête) : Pages Jaunes inverse, 118712, Google, Bing et DuckDuckGo avec les variantes de format entre guillemets, tellows, dorks site:facebook, leboncoin et linkedin. Liste d'annuaires génériques dans un fichier de données partagé.
status.py : catégories numéro, à vérifier soi-même. Dans app.js, bloc « Numéro » en tête, avec les alertes virtuel et non attribué et l'avertissement « numéro d'exemple » pour 0612345678.

## Critères d'acceptation
Tests hors ligne sur un extrait figé de MAJNUM :
- 0644660000 donne ONOF virtuel ;
- 0612345678 donne SFR0 ;
- 0799999999 donne non attribué ;
- 0972010000 donne MIXW.
Recherche d'un numéro en 3 s ou moins avec le cache chaud. Témoin +33612345678 : 0 compte et 0 confirmé. Aucun module PHONE ne fait de requête vers un service qui envoie un SMS ou un appel (test garde-fou vert).

---
Contexte : lire docs/HANDOFF.md, CLAUDE.md et docs/PLAN_DEBAT_2.md. Un commit par tâche, `pytest -q` vert, `scripts.eval_tp` et `scripts.bench` avant/après.

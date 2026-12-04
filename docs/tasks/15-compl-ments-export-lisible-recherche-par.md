# Tâche 15 — Compléments : export lisible, recherche par nom, RDAP

## Pourquoi
Rapport utilisable pour les TP et les CTF ; vraie recherche pour l'entrée nom + prénom (aujourd'hui de simples liens) ; RDAP prévu au plan pour les domaines personnels.

## Comment
Export : JSON nettoyé (sans les clés _, avec un bloc summary par niveau), @media print qui cache le graphe et les onglets, puis un rapport .md côté client (cible, date, durée, fiche, confirmés avec leur preuve, possibles, pivots, sources en échec groupées, mention d'usage légal). app/modules/name_search.py : GitHub search/users q=fullname:"…" et Bluesky searchActors. Seuls sont gardés les résultats dont le nom normalisé contient le prénom ET le nom, en category=link (candidats) avec un bouton « relancer ce pseudo » ; jamais comptés comme comptes ni confirmés ; quota GitHub partagé (tâche 9). app/modules/rdap.py (domaine et IP) via rdap.org, timeout 12 s, repli « injoignable depuis ce réseau ».

## Critères d'acceptation
Export JSON : aucune clé commençant par _ et un bloc summary présent. Aperçu d'impression : le graphe n'est pas visible. « Beau Lebens » -> beaulebens dans les candidats, aucun candidat compté dans les compteurs de comptes. Nom inventé -> 0 candidat. RDAP wikipedia.fr -> registrar et dates en moins de 12 s. Test hors ligne : un ConnectError RDAP donne status_detail='network' et non une exception.

---
Contexte : lire docs/HANDOFF.md et CLAUDE.md. Un commit par tâche, `pytest -q` vert, banc `scripts.bench` avant/après.

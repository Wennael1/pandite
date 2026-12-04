# Tâche 17 — SearXNG + onglet Dorks avancé

- SearXNG auto-hébergé (service Docker à côté de l'appli, sans compte), format JSON activé.
- Module `dorks` (inputs : nom, email, pseudo) : requêtes ciblées (site:linkedin.com/in, filetype:pdf, « AKA »…),
  ne garder un résultat que si le nom / pseudo apparaît réellement dans le titre ou l'extrait.
- Onglet « Dorks » : constructeur (opérateurs site:, intitle:, filetype:, exclusions), modèles prêts à l'emploi,
  plusieurs moteurs, liens ouverts par l'utilisateur.
- Critères : nom inventé -> 0 résultat gardé ; « Linus Torvalds » -> résultats pertinents en < 15 s.


---
Contexte : lire docs/HANDOFF.md et CLAUDE.md. Un commit par tâche, `pytest -q` vert, banc `scripts.bench` avant/après.

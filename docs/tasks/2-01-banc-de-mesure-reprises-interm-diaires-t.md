# Plan 2, tâche 1 [commun] — Banc de mesure : reprises intermédiaires, témoins inventés, cas domaine, garde-fou URL

## Pourquoi
Sans mesure par étape ni témoin négatif, on ne peut pas prouver qu'une tâche apporte du rappel sans faux positifs. La chaîne coupée en amont (9GAG, commentaire TikTok) masque aujourd'hui tout progrès : oldnick42 0/8, nickc99 0/5.

## Comment
Nouveau fichier tests/fixtures/tp_stages.json, sans modifier tp_cases.json. Il contient :
- les starts intermédiaires nickb_1, NickB et Xx_EXEMPLE99_xX avec leurs attendus ;
- 2 pseudos inventés aléatoires (attendu [] et 0 confirmé ou probable) ;
- domain_cases : troyhunt.com, jvns.ca, example.com, un domaine inventé .invalid et wikipedia.fr (organisation) ;
- les témoins +33612345678 (fictif) et nom inventé « Zorbak Quilmendre ».
Trello, BNB, Mastodon hosnet, l'avis Google Maps et le commentaire TikTok sont marqués « hors portée automatique » et exclus du dénominateur.
scripts/eval_tp.py lit les deux fichiers et affiche par cas : trouvé par étape (vague 1, pivots, Wayback, avatar), extra_confirmed/extra_possible par module, durée. Code de sortie non nul si un témoin inventé produit un résultat confirmé ou probable. Les entrées pas encore gérées sont indiquées « non applicable ».
Ajout de tests/test_guardrails.py (hors ligne) : il parcourt toutes les URL littérales des app/modules/*.py et échoue sur un segment de chemin reset, recover, forgot, otp, send-sms ou password. Il ne déclenche pas sur 'verified'.
Section « Téléphone : exclu, et pourquoi » dans CLAUDE.md (TEL-07) : WhatsApp, Signal, parcours de récupération et SMS, ignorant, Truecaller/Sync.me/GetContact, HLR et portabilité payants.

## Critères d'acceptation
python -m scripts.eval_tp affiche les rappels par étape pour tous les cas, dans un temps inférieur ou égal à 10 min. Les 2 pseudos inventés donnent 0 confirmé et 0 probable (sortie 0 aujourd'hui). Le test garde-fou est vert sur le code actuel et rouge sur un module factice contenant /forgot-password. pytest -q est vert. tp_cases.json n'est pas modifié (git diff vide).

---
Contexte : lire docs/HANDOFF.md, CLAUDE.md et docs/PLAN_DEBAT_2.md. Un commit par tâche, `pytest -q` vert, `scripts.eval_tp` et `scripts.bench` avant/après.

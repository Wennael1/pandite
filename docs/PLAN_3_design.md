# Refonte visuelle et nouveau nom (proposition UX, aucun fichier modifié)

J'ai lu `app/static/index.html`, `style.css`, `comptes.html`, `image.html` et la structure de `app.js`, `image.js` et `comptes.js`. Je n'ai modifié aucun fichier et je n'ai fait aucune requête vers des personnes : seulement des recherches web sur les noms proposés.

## 1. Ce qui gêne dans l'interface actuelle

1. **Le titre d'accueil prend trop de place.** Le grand titre « Qu'est-ce qui est public… » et le fond lumineux décoratif poussent la barre de recherche vers le bas.
2. **Le bruit est aussi visible que les résultats.** Six cartes de chiffres ont toutes la même taille, alors que « Non trouvés » et « Sans réponse » n'apportent presque rien.
3. **Le graphe en étoile est mal placé.** Il occupe 5/12 de la largeur et reste fixe à l'écran pendant le défilement, pour une information faible : tous les comptes y sont reliés au centre.
4. **Il n'y a pas de vue propre à chaque type d'entrée.** Un domaine, un téléphone et un pseudo s'affichent tous en cartes de comptes. Les ports, le DNS, les certificats ou l'historique d'un domaine n'ont pas leur propre affichage.
5. **L'analyse d'image existe en double.** `image.html` reproduit le bloc `#img-result` de `index.html`.
6. **Accessibilité :**
   - le statut n'est indiqué que par la couleur ;
   - les onglets n'ont pas les attributs `role="tab"` et `aria-selected` ;
   - les boutons de type sont dans un groupe `radiogroup` mais n'ont pas `aria-checked` ;
   - la progression n'est pas annoncée aux lecteurs d'écran (`aria-live`) ;
   - les animations ignorent le réglage « réduire les animations » (`prefers-reduced-motion`) ;
   - le gris `--faint` (#5a5f73 sur #07080c, environ 3:1) est trop pâle pour du texte ;
   - le bouton « Fichier » utilise un emoji.
7. **Pas de thème clair** : la feuille impose `color-scheme: dark`. Les effets de flou (`backdrop-filter`) sur chaque panneau sont aussi coûteux sur mobile.
8. **`comptes.html` charge le même `style.css` sans numéro de version.** Toute refonte de ce fichier change donc aussi la page « Mes comptes ». Ce risque est traité dans le plan.

## 2. Principes de la refonte

- **Un seul écran, la recherche toujours visible.** La barre se réduit en haut de page dès qu'une recherche démarre, comme dans Linear ou osint.industries. Raccourcis : `/` ou `Ctrl+K` pour revenir à la barre.
- **La fiche d'abord, les preuves ensuite.** En haut, une fiche d'identité qui rassemble nom, photos, lieux, liens et emails trouvés. Chaque fait indique sa source et le nombre de sources qui concordent.
- **Regroupement strict par niveau de confiance :**
  - **Confirmés** : ouverts, chacun avec sa preuve visible (« même avatar + lien Gravatar ») ;
  - **Possibles** : repliés, avec leur nombre ;
  - **Sans réponse** : regroupés par cause en bas de page ;
  - **Non trouvés** : seulement dans « Détails techniques ».
  - Jamais de mélange entre ces groupes.
- **Des vues propres à chaque type d'entrée**, accessibles par onglets : Fiche · Comptes · Infra · Chronologie · Carte · Graphe · Brut (JSON). Un onglet sans donnée est grisé avec son compteur à 0, il ne disparaît pas.
- **Le statut ne repose jamais sur la seule couleur.** Chaque niveau a une forme et un mot : ✓ Confirmé, ◐ Possible, ? Sans réponse, – Non trouvé.
- **Des résultats en continu sans saut de mise en page :**
  - chaque section a un emplacement réservé (squelette de chargement) ;
  - les nouveaux résultats s'ajoutent à la fin de leur section, avec un liseré « nouveau » pendant 2 s ;
  - le tri final ne s'applique qu'à la fin, ou au clic sur « Trier ».

## 3. Maquette de l'écran d'accueil

```
┌──────────────────────────────────────────────────────────────────────────┐
│ ◉ Lueur                                 18 modules ▾   Mes comptes   ◐/☀ │
├──────────────────────────────────────────────────────────────────────────┤
│                                                                          │
│                   Ce qui reste visible de vous en ligne.                 │
│                                                                          │
│   ┌────────────────────────────────────────────────────────────────┐     │
│   │ [Auto ▾] │ email, pseudo, +33…, domaine, IP, nom, image  │ ⏎ │     │
│   └────────────────────────────────────────────────────────────────┘     │
│     Détecté : EMAIL · 9 modules        [□ Mode approfondi (≈690 sites)]  │
│                                                                          │
│   ┌ Email ┐ ┌ Pseudo ┐ ┌ Téléphone ┐ ┌ Domaine/IP ┐ ┌ Nom ┐ ┌ Image ┐    │
│   │ 9 mod.│ │ 6 mod. │ │  3 mod.   │ │   7 mod.   │ │liens│ │ 4 mod.│    │
│   └───────┘ └────────┘ └───────────┘ └────────────┘ └─────┘ └───────┘    │
│     (cartes cliquables : forcer le type + exemple de saisie au survol)   │
│                                                                          │
│   Récentes  ─────────────────────────────────────────────────────────    │
│   ✉ test@exemple.fr   12 conf. · il y a 2 h                         ›    │
│   @ janedoe            7 conf. · hier                               ›    │
│                                                                          │
│   ⓘ Google non connecté : GHunt inactif.  [Connecter]  [Plus tard]       │
│   Usage légal : soi-même, personnes consentantes, CTF.                   │
└──────────────────────────────────────────────────────────────────────────┘
```

- Glisser une image n'importe où sur la page bascule le type sur Image (déjà en partie fait sur `.search-box`).
- « Récentes » s'appuie sur l'historique SQLite déjà prévu, à afficher seulement si la route existe.

## 4. Maquette de l'écran de résultats (ordinateur, ≥ 1100 px)

```
┌──────────────────────────────────────────────────────────────────────────┐
│ ◉ Lueur │ [EMAIL] test@exemple.fr                    ⏎ │ ■ Stop │ ⋯     │
├──────────────────────────────────────────────────────────────────────────┤
│ ▓▓▓▓▓▓▓▓▓▓▓▓▓▓░░░░░  14/18 modules · 11 s   ✓ 12  ◐ 5  ? 9   [Détails ▾] │
├──────────────────────────────────────────────────────────────────────────┤
│ Fiche │ Comptes 17 │ Infra 6 │ Chronologie 23 │ Carte 2 │ Graphe │ Brut   │
├───────────────────────────────────────────┬──────────────────────────────┤
│ ┌──────┐  Jane Doe            ✓ 3 sources │ PISTES À RELANCER            │
│ │photo │  Lyon, FR · Dev @Acme   ✓ 2      │ @janedoe   (Gravatar)   ▶    │
│ │ ×3   │  jane@… · @janedoe · +33…        │ @jdoe_dev  (GitHub)     ▶    │
│ └──────┘  Avatars identiques sur 4 sites  │ jd@acme.io (commit)     ▶    │
│                                           │ ─────────────────────────    │
│ ✓ CONFIRMÉS (12)                          │ FUITES (noms seuls)          │
│ ┌─────────────────┐ ┌─────────────────┐   │ • Canva 2019  • Adobe 2013   │
│ │▣ GitHub    ✓    │ │▣ X         ✓    │   │ ─────────────────────────    │
│ │ @janedoe        │ │ @janedoe        │   │ ACTIONS                      │
│ │ Preuve: même    │ │ Preuve: lien    │   │ [Exporter JSON] [Rapport]    │
│ │ avatar+Gravatar │ │ Gravatar        │   │ [Relancer modules en échec]  │
│ │ créé 2014 · 42… │ │ créé 2016       │   │                              │
│ └─────────────────┘ └─────────────────┘   │                              │
│ ▸ ◐ POSSIBLES (5)      — cliquer pour voir│                              │
│ ▸ ? SANS RÉPONSE (9)   anti-bot 6 · délai 3                              │
│ ▸ – Non trouvés (131)  (détails techniques)                              │
└───────────────────────────────────────────┴──────────────────────────────┘
```

**Onglet Infra** (type domaine ou IP, sans scan actif : Shodan InternetDB, crt.sh, DNS, RDAP, Wayback) :

```
│ Domaine acme.io   RDAP: créé 2015 · OVH · expire 2027                    │
│ ┌ IP & ports ───────────────┐ ┌ DNS ────────────┐ ┌ Sous-domaines (crt) ┐│
│ │51.x.x.x  AS16276 OVH  FR  │ │A  51.x.x.x      │ │ mail.acme.io  actif ││
│ │ 22 ssh · 80 http · 443 tls│ │MX mx1.ovh.net   │ │ old.acme.io   mort  ││
│ │ CVE connues : 2 (InternetDB)│ │SPF ✓ DMARC ✗    │ │ …    [+38]          ││
│ └───────────────────────────┘ └─────────────────┘ └─────────────────────┘│
│ Historique : sites passés (Wayback) 2015 ▮▮▮▯▯▮▮▮▮ 2026                  │
```

**Onglet Chronologie** : axe vertical par année. Il rassemble les dates déjà présentes dans les données : création de compte, certificats crt.sh, première capture Wayback, date des fuites, date EXIF, enregistrement RDAP. Chaque point indique sa source.

**Onglet Carte** : carte OpenStreetMap en iframe, comme `#img-map` aujourd'hui. Elle place les points EXIF GPS, la géolocalisation IP (marquée « approximative ») et les lieux de profil géocodés. Une légende indique le niveau de confiance de chaque point.

**Onglet Graphe** : à la place de l'étoile, un graphe d'entités (email → pseudos → comptes → domaines) qui montre les chemins de pivot. Il reste en SVG fait maison, ou utilise une bibliothèque recopiée en local (pas de CDN, l'outil tourne en LAN). Un clic sur un nœud filtre les autres vues.

**Mobile (< 640 px) :**

```
┌────────────────────────┐
│ ◉  [test@exe…   ] ⏎  ⋯ │  ← barre compacte collée en haut
│ ▓▓▓▓▓░ 14/18 · ✓12 ◐5  │
├────────────────────────┤
│ [photo] Jane Doe       │
│ Lyon · ✓3 sources      │
│ ✓ CONFIRMÉS (12)       │
│ ┌────────────────────┐ │
│ │▣ GitHub ✓ @janedoe │ │  ← cartes sur une colonne, preuve en 1 ligne
│ └────────────────────┘ │
│ ▸ ◐ Possibles (5)      │
├────────────────────────┤
│ Fiche Comptes Infra ⋯  │  ← barre d'onglets en bas, zones tactiles ≥ 44 px
└────────────────────────┘
```

Sur mobile, la colonne « Pistes / Fuites / Actions » devient un panneau qui s'ouvre depuis le bas.

## 5. Couleurs (variables CSS)

Ambre « lueur » pour la marque et les actions. Les couleurs des niveaux de confiance sont distinctes de l'ambre, et « sans réponse » est neutre : c'est une absence de donnée, pas une alerte. Contraste visé : AA (4,5:1) pour tout le texte, à vérifier avec un outil de contraste.

```css
:root {
  /* clair */
  --bg:#F7F7F5; --surface:#FFFFFF; --surface-2:#F0F0EC; --border:#E2E2DC; --border-strong:#C9C9C1;
  --text:#16181D; --text-2:#4A505C; --text-3:#6B7180;
  --accent:#B86E00; --accent-fg:#FFFFFF; --accent-soft:#FDF1DC; --focus:#B86E00;
  --ok:#157F3D;   --ok-soft:#E3F5EA;      /* ✓ confirmé */
  --maybe:#1D5FBF; --maybe-soft:#E4EEFB;  /* ◐ possible */
  --none:#5E6472; --none-soft:#ECEDF0;    /* ? sans réponse / – non trouvé */
  --danger:#B42318; --danger-soft:#FDECEA;
  --radius-sm:6px; --radius:10px; --radius-lg:14px;
  --shadow:0 1px 2px rgba(0,0,0,.06),0 4px 16px rgba(0,0,0,.06);
  --space:4px; /* multiples de 4 */
  color-scheme: light dark;
}
@media (prefers-color-scheme: dark) { :root:not([data-theme="light"]) { /* = bloc sombre */ } }
:root[data-theme="dark"] {
  --bg:#0B0D12; --surface:#12151C; --surface-2:#191D26; --border:#242935; --border-strong:#343B4A;
  --text:#E8EAF0; --text-2:#A3AABA; --text-3:#7F8798;
  --accent:#F2A93B; --accent-fg:#1A1205; --accent-soft:rgba(242,169,59,.14); --focus:#F2A93B;
  --ok:#3DD68C; --ok-soft:rgba(61,214,140,.13);
  --maybe:#7AB2FF; --maybe-soft:rgba(122,178,255,.13);
  --none:#8E95A5; --none-soft:rgba(142,149,165,.12);
  --danger:#FF7A6E; --danger-soft:rgba(255,122,110,.13);
  --shadow:0 1px 0 rgba(255,255,255,.03) inset,0 8px 24px rgba(0,0,0,.4);
}
@media (prefers-reduced-motion: reduce){ *{animation:none!important;transition:none!important} }
```

- Le choix clair / sombre se fait par un bouton dans la barre du haut. Il est mémorisé dans `localStorage`, dans un `try/catch`.
- Les anciens noms de variables restent pour la transition (`--panel:var(--surface)`, `--line:var(--border)`, `--muted:var(--text-2)`, `--found:var(--ok)`, etc.). La page « Mes comptes » suit ainsi sans changement.
- Plus de flou (`backdrop-filter`) ni de fond lumineux décoratif. On garde des panneaux pleins, avec une simple ombre.

## 6. Typographie

- **Texte** : Inter, en police variable hébergée en local dans `/static/fonts` (outil en LAN, pas de Google Fonts). Repli : `ui-sans-serif, system-ui, "Segoe UI", Roboto`.
- **Valeurs** (identifiants, IP, empreintes, DNS) : JetBrains Mono, en local. Repli : `ui-monospace, "Cascadia Code", Consolas`.
- **Tailles** : 12 / 13 / 14 (texte des cartes) / 16 (texte courant, saisie) / 20 (titres de section) / 28 (nom sur la fiche) / 40 (titre d'accueil, unique).
  - Graisses : 400 / 500 / 600 / 700 pour le nom seulement.
  - Interlignage : 1,5 pour le texte, 1,2 pour les titres.
- Chiffres à largeur fixe (`font-variant-numeric: tabular-nums`) pour les compteurs et les durées.
- Les petites capitales espacées ne servent qu'aux en-têtes de section (« CONFIRMÉS »), en 12 px avec un espacement de 0,06em.

## 7. Accessibilité (liste à cocher)

- [ ] Types d'entrée : vrai `fieldset` avec boutons radio stylés, ou `role="radio"` + `aria-checked` + navigation aux flèches.
- [ ] Onglets : `role="tablist"`, `tab`, `tabpanel`, `aria-selected`, flèches gauche / droite.
- [ ] Progression : `<progress>` + une zone `aria-live="polite"` qui annonce « 12 confirmés, recherche terminée » une seule fois, sans annoncer chaque module.
- [ ] Focus visible : `:focus-visible { outline: 2px solid var(--focus); outline-offset: 2px }`.
- [ ] Zones tactiles d'au moins 44 px sur mobile ; icônes SVG avec `aria-hidden` et texte, pas d'emoji.
- [ ] Graphe et carte : une liste textuelle équivalente à côté. Le graphe et la carte ne doivent pas être la seule façon d'accéder aux données.
- [ ] Liens externes : icône ↗ et texte « (nouvel onglet) » réservé aux lecteurs d'écran.

## 8. Plan de mise en œuvre sans casser « Mes comptes »

**Étape 0 : filet de sécurité.**
- Ajouter un test qui vérifie que `comptes.html` contient bien les éléments dont `comptes.js` dépend : `g-status`, `g-connected`, `g-who`, `g-logout`, `g-form`, `g-login`, `g-token`, `g-submit`, `g-error`, `key-list`, `key-tpl`, les boutons `data-method="firefox|manual"` et les deux `ol.steps[data-method]`.
- Faire une capture d'écran de référence de `/comptes` (Playwright est déjà installé) dans les deux thèmes.

**Étape 1 : séparer la feuille de style.**
- `base.css` : variables, remise à zéro, barre du haut, `.go`, `.ghost`, `.small`, `.tabs`, `.tab`, `.error`, `.muted`, `.warn`.
- `comptes.css` : les règles `.accounts`, `.acc-*`, `.steps`, `.key-*` et `.acc-form`, recopiées telles quelles.
- `comptes.html` charge `base.css` + `comptes.css` avec un numéro `?v=`. On ne touche ni au HTML ni au JS de cette page, sauf le nom de la marque.

**Étape 2 : couleurs et thèmes.**
- Nouvelles variables, clair et sombre, avec les alias des anciens noms.
- Bouton de thème dans la barre du haut.
- Suppression de `.bg-glow` et des effets de flou. `/comptes` en profite automatiquement.

**Étape 3 : structure et accueil.**
- Nouvelle barre de recherche : sélecteur de type intégré, détection affichée sous la barre, cartes de types avec le nombre de modules.
- La logique de `app.js` ne change pas : `state`, `search()`, `handle()` et le flux `/api/search/stream` restent tels quels. Seuls changent le HTML et les fonctions `render*`.

**Étape 4 : écran de résultats.**
- Découper `render()` en `renderHeader`, `renderSheet` (reprend `buildProfile`), `renderAccounts`, `renderSide` et `renderTechDetails`.
- Le regroupement par confiance réutilise `bucket()` et `levelRank()`. La preuve vient du champ `confirmation` / `via`.
- Les possibles sont repliés par défaut. Les sans-réponse passent dans `renderUnknownGroups`, qui existe déjà.

**Étape 5 : vues par type.**
- Infra (domaine / IP) à partir des modules DNS, ipwho.is, InternetDB, crt.sh, RDAP et Wayback existants.
- Chronologie, puis Carte (iframe OSM, comme l'image), puis Graphe d'entités.
- Un commit par vue.

**Étape 6 : fusion de l'image.**
- `image.html` devient une redirection vers `/?type=image`. On garde la route pour les anciens liens.
- `image.js` affiche sa sortie dans les onglets Fiche, Carte et Chronologie.

**Étape 7 : mobile, accessibilité et raccourcis.**
- Barre d'onglets en bas, panneau qui s'ouvre depuis le bas.
- Raccourcis : `/`, `Ctrl+K`, `j` / `k` pour passer d'une carte à l'autre, `Échap`, `e` pour exporter.
- Vérifier qu'il n'y a pas de défilement horizontal à 360 px.

**Étape 8 : renommage.**
- `<title>`, logo, favicon, README, nom du service docker-compose.
- Préfixe des clés `localStorage`, en migrant les anciennes clés si elles existent.
- Le dépôt peut garder son nom au début.

Après chaque étape : tests rapides (`pytest -q`) et comparaison avec la capture de `/comptes`.

## 9. Huit pistes de nom

Vérification faite par recherche web le 2026-12-01 (« nom + OSINT », « nom + OSINT github ») :

| Nom | Résultat de la recherche | Pourquoi ce nom |
|---|---|---|
| **Lueur** | aucun outil OSINT trouvé | Une faible lumière qui révèle ce qui reste visible : c'est exactement ce que l'outil montre de soi. |
| **Sillage** | aucun outil OSINT trouvé | La trace qu'on laisse derrière soi en ligne : l'empreinte numérique. |
| **Lanterne** | aucun outil OSINT trouvé | On la tient à la main pour explorer pas à pas, comme les pivots successifs. |
| **Luciole** | aucun outil OSINT trouvé | Une petite lumière dans le noir, sympathique, facile à retenir, avec une mascotte possible. |
| **Faisceau** | aucun outil OSINT trouvé | Un rayon dirigé, et aussi un « faisceau d'indices » : rappelle la confirmation par plusieurs sources. |
| **Lucarne** | aucun outil OSINT trouvé | Une ouverture sur ce qui est public, sans entrer dans la maison : l'esprit légal de l'outil. |
| **Balise** | aucun outil OSINT trouvé | Un repère lumineux et un signal. Attention, le mot désigne aussi une balise HTML, ce qui peut gêner la recherche. |
| **Fanal** | aucun outil OSINT trouvé | Le feu d'un phare ou d'un navire : court (5 lettres), rare, se prononce de la même façon en français et en anglais. |

**Noms écartés parce qu'un outil proche existe déjà :**
- **Glint** : outil OSINT GitHub sur Codeberg (sinner/glint) ;
- **Pharos / Phare** : tableau de bord OSINT « pharos-ai » ;
- **Vigie** : « La Vigie », annuaire de ressources OSINT ;
- **Lumen** : confusion avec Lumen Database et l'opérateur Lumen.

**Recommandation : Lueur.**
- Le nom est court, rare et s'accorde avec la palette ambre et le logo (un point lumineux).
- Il traduit la promesse de l'outil : « ce qui reste visible de vous ».
- Choix de repli si le nom doit marcher aussi pour des anglophones : **Fanal**, puis **Sillage**.

Ces recherches sont limitées. Avant d'adopter un nom, il faut vérifier directement GitHub, PyPI et Docker Hub, ainsi que la disponibilité du nom de domaine.

## Fichiers lus

- app\static\index.html
- app\static\style.css
- app\static\comptes.html
- app\static\image.html
- app\static\app.js (structure)
- app\static\image.js et comptes.js (structure)
- CLAUDE.md

## Sources

- [Glint, outil OSINT GitHub sur Codeberg (miroir)](https://reading.serenaabinusa.workers.dev/readme-https-codeberg.org/sinner/glint)
- [Pharos AI, tableau de bord OSINT](https://www.mdskills.ai/ko/skills/pharos-ai)
- [La Vigie, ressources OSINT](https://undercodetesting.com/osint-tools-and-resources-for-cybersecurity-investigations/)
- [awesome-osint](https://GITHUB.COM/jivoi/awesome-osint)
- [OSINT Framework (lockfale)](https://ossinsight.io/analyze/lockfale/OSINT-Framework)
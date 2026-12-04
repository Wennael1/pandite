"""Outils de comparaison de noms de personnes (entrée « nom + prénom »).

- normalize : minuscules, sans accents, apostrophes unifiées, tirets remplacés par des espaces ;
- split_name : découpages possibles prénom(s) / nom, les particules (de, du, van…) restent avec le nom ;
- name_match : exact | compose | partiel | non entre le nom cherché et un candidat (prénoms, nom) ;
- score_candidate : barème N4 (+3 nom exact, +2 mot-clé, +3 deux sources, −2 prénom composé,
  −2 compte de moins de 30 jours, −1 lieu explicitement différent) ;
- classify_keyword : lecture du mot-clé (ville, département, code postal, année, entreprise), sans réseau.

Un candidat trouvé par le nom seul reste « possible » : ces fonctions trient, elles ne confirment jamais.
"""
from __future__ import annotations

import re
import unicodedata

EXACT, COMPOSE, PARTIEL, NON = "exact", "compose", "partiel", "non"
_RANK = {EXACT: 3, COMPOSE: 2, PARTIEL: 1, NON: 0}

PARTICLES = {"de", "du", "des", "d'", "la", "le", "les", "l'", "van", "von", "der", "den", "ter", "di", "da",
             "del", "della", "dos", "das", "do", "ben", "bin", "el", "al", "af", "zu", "y", "st", "saint", "sainte"}

COMPANY_MARKERS = {"sa", "sas", "sasu", "sarl", "eurl", "sci", "snc", "scop", "scp", "selarl", "gie", "ei",
                   "societe", "ste", "group", "groupe", "holding", "inc", "ltd", "gmbh", "llc", "corp",
                   "consulting", "conseil", "entreprise", "cabinet", "association"}

DEPARTEMENTS = {
    "01": "Ain", "02": "Aisne", "03": "Allier", "04": "Alpes-de-Haute-Provence", "05": "Hautes-Alpes",
    "06": "Alpes-Maritimes", "07": "Ardèche", "08": "Ardennes", "09": "Ariège", "10": "Aube", "11": "Aude",
    "12": "Aveyron", "13": "Bouches-du-Rhône", "14": "Calvados", "15": "Cantal", "16": "Charente",
    "17": "Charente-Maritime", "18": "Cher", "19": "Corrèze", "2A": "Corse-du-Sud", "2B": "Haute-Corse",
    "21": "Côte-d'Or", "22": "Côtes-d'Armor", "23": "Creuse", "24": "Dordogne", "25": "Doubs", "26": "Drôme",
    "27": "Eure", "28": "Eure-et-Loir", "29": "Finistère", "30": "Gard", "31": "Haute-Garonne", "32": "Gers",
    "33": "Gironde", "34": "Hérault", "35": "Ille-et-Vilaine", "36": "Indre", "37": "Indre-et-Loire",
    "38": "Isère", "39": "Jura", "40": "Landes", "41": "Loir-et-Cher", "42": "Loire", "43": "Haute-Loire",
    "44": "Loire-Atlantique", "45": "Loiret", "46": "Lot", "47": "Lot-et-Garonne", "48": "Lozère",
    "49": "Maine-et-Loire", "50": "Manche", "51": "Marne", "52": "Haute-Marne", "53": "Mayenne",
    "54": "Meurthe-et-Moselle", "55": "Meuse", "56": "Morbihan", "57": "Moselle", "58": "Nièvre", "59": "Nord",
    "60": "Oise", "61": "Orne", "62": "Pas-de-Calais", "63": "Puy-de-Dôme", "64": "Pyrénées-Atlantiques",
    "65": "Hautes-Pyrénées", "66": "Pyrénées-Orientales", "67": "Bas-Rhin", "68": "Haut-Rhin", "69": "Rhône",
    "70": "Haute-Saône", "71": "Saône-et-Loire", "72": "Sarthe", "73": "Savoie", "74": "Haute-Savoie",
    "75": "Paris", "76": "Seine-Maritime", "77": "Seine-et-Marne", "78": "Yvelines", "79": "Deux-Sèvres",
    "80": "Somme", "81": "Tarn", "82": "Tarn-et-Garonne", "83": "Var", "84": "Vaucluse", "85": "Vendée",
    "86": "Vienne", "87": "Haute-Vienne", "88": "Vosges", "89": "Yonne", "90": "Territoire de Belfort",
    "91": "Essonne", "92": "Hauts-de-Seine", "93": "Seine-Saint-Denis", "94": "Val-de-Marne",
    "95": "Val-d'Oise", "971": "Guadeloupe", "972": "Martinique", "973": "Guyane", "974": "La Réunion",
    "976": "Mayotte",
}

_APOS = str.maketrans({"’": "'", "‘": "'", "`": "'", "´": "'"})


def normalize(s: str | None, keep_hyphens: bool = False) -> str:
    """« Jean-Luc  ÉLOI » -> « jean luc eloi » (tirets gardés si keep_hyphens)."""
    s = unicodedata.normalize("NFKD", (s or "").translate(_APOS))
    s = "".join(c for c in s if not unicodedata.combining(c)).lower()
    s = re.sub(r"'\s*", "' ", s)  # « d'Artagnan » -> « d' artagnan » : la particule devient un mot
    s = re.sub(r"[^a-z0-9' -]" if keep_hyphens else r"[^a-z0-9' ]", " ", s)
    return " ".join(s.split())


_DEPT_BY_NAME = {normalize(v): k for k, v in DEPARTEMENTS.items()}


def _core_surname(nom: str) -> str:
    """Nom sans ses particules de tête : « de La Fontaine » -> « fontaine »."""
    words = normalize(nom).split()
    while len(words) > 1 and words[0] in PARTICLES:
        words.pop(0)
    return " ".join(words)


def split_name(full: str) -> list[tuple[str, str]]:
    """Découpages (prénoms, nom) plausibles, le plus probable d'abord (nom = dernier mot avec ses particules).

    « Jean Pierre Dupont » -> [("Jean Pierre", "Dupont"), ("Jean", "Pierre Dupont")] ;
    « Jean de La Fontaine » -> [("Jean", "de La Fontaine")].
    """
    words = full.split()
    out: list[tuple[str, str]] = []
    for i in range(len(words) - 1, 0, -1):
        if normalize(words[i - 1]) in PARTICLES or normalize(words[i - 1]).endswith("'"):
            continue  # une particule ne termine pas un prénom
        if normalize(words[i]) in PARTICLES and i == len(words) - 1:
            continue
        out.append((" ".join(words[:i]), " ".join(words[i:])))
    return out


def _given_names(prenoms: str) -> list[str]:
    """Prénoms d'état civil (« JEAN-LUC, PIERRE ») -> ["jean-luc", "pierre"]."""
    return [p for p in normalize(prenoms.replace(",", " "), keep_hyphens=True).split() if p.strip("-")]


def _match_given(query_given: str, prenoms: str) -> str:
    q = normalize(query_given)  # tirets -> espaces : « Jean-Pierre » vaut « Jean Pierre »
    given = _given_names(prenoms)
    if not q or not given:
        return NON
    flat = [g.replace("-", " ") for g in given]
    # prénom usuel, ou plusieurs prénoms d'état civil donnés dans l'ordre
    for k in range(1, len(flat) + 1):
        if q == " ".join(flat[:k]):
            return EXACT
    first = flat[0].split()
    qw = q.split()
    if len(qw) < len(first) and first[:len(qw)] == qw:
        return COMPOSE  # « Jean » face à « Jean-Luc »
    if q in flat[1:]:
        return COMPOSE  # prénom secondaire
    if len(qw) == 1 and len(qw[0]) == 1 and flat[0].startswith(qw[0]):
        return PARTIEL  # initiale
    return NON


def name_match(query: str, prenoms: str | None, nom: str | None) -> str:
    """Compare le nom cherché (« Jean de La Fontaine ») à un candidat (prénoms, nom de famille).

    exact : même nom de famille (particules comprises ou non) et même prénom usuel ;
    compose : même nom, le prénom cherché n'est qu'une partie (« Jean » / « Jean-Luc ») ou un prénom secondaire ;
    partiel : même nom, prénom différent ; non : nom de famille différent.
    """
    if not nom:
        return NON
    best = NON
    full_cand = normalize(nom)
    for q_given, q_nom in split_name(query):
        if normalize(q_nom) != full_cand and _core_surname(q_nom) != _core_surname(nom):
            continue
        level = _match_given(q_given, prenoms or "")
        if level == NON:
            level = PARTIEL
        if _RANK[level] > _RANK[best]:
            best = level
    return best


def score_candidate(match: str, *, keyword_hit: bool | None = None, sources: int = 1,
                    compose_prenom: bool = False, account_age_days: float | None = None) -> tuple[int, list[str]]:
    """Barème N4 -> (score, critères lisibles). keyword_hit : True concorde, False lieu différent, None inconnu."""
    score, criteria = 0, []
    if match == EXACT:
        score += 3
        criteria.append("nom exact")
    elif match == COMPOSE:
        score += 1
        criteria.append("nom proche")
    if keyword_hit is True:
        score += 2
        criteria.append("mot-clé")
    elif keyword_hit is False:
        score -= 1
        criteria.append("lieu différent")
    if sources >= 2:
        score += 3
        criteria.append("deux sources")
    if compose_prenom:
        score -= 2
        criteria.append("prénom composé")
    if account_age_days is not None and account_age_days < 30:
        score -= 2
        criteria.append("compte récent")
    return score, criteria


def _dept_from_postcode(cp: str) -> str:
    if cp.startswith("97"):
        return cp[:3]
    if cp.startswith("20"):
        return "2A" if cp[:3] in ("200", "201") else "2B"
    return cp[:2]


def classify_keyword(keyword: str | None) -> dict:
    """Lit le mot-clé sans réseau.

    Renvoie {kind, commune, departement, code_postal, annee, entreprise} ; kind = ville | departement |
    code_postal | annee | entreprise | None. Un mot inconnu est d'abord lu comme une ville : le module le
    vérifie (geo.api.gouv.fr) et le repasse en « entreprise » si aucune commune ne porte ce nom.
    """
    out: dict = {"kind": None, "commune": None, "departement": None, "code_postal": None,
                 "annee": None, "entreprise": None}
    if not keyword or not keyword.strip():
        return out
    rest: list[str] = []
    for tok in re.split(r"[\s,;/]+", keyword.strip()):
        t = tok.strip("()[].")
        if re.fullmatch(r"\d{5}", t):
            out["code_postal"], out["departement"] = t, _dept_from_postcode(t)
        elif re.fullmatch(r"(19|20)\d{2}", t) and 1900 <= int(t) <= 2030:
            out["annee"] = int(t)
        elif re.fullmatch(r"0?[1-9]|[1-8]\d|9[0-5]|97[1-46]|2[abAB]", t):
            out["departement"] = t.upper().zfill(2)
        elif t:
            rest.append(t)
    text = " ".join(rest)
    norm = normalize(text)
    if norm:
        if norm in _DEPT_BY_NAME:
            out["departement"] = _DEPT_BY_NAME[norm]
        elif set(norm.split()) & COMPANY_MARKERS:
            out["entreprise"] = text
        else:
            out["commune"] = text
    for kind in ("entreprise", "commune", "code_postal", "departement", "annee"):
        if out[kind]:
            out["kind"] = "ville" if kind == "commune" else kind
            break
    return out

"""Générateur d'identité fictive cohérente pour un sock puppet (personas v2).

Tout est tiré au hasard, localement : prénom courant du pays, NOM DE FAMILLE INVENTÉ (syllabes de la langue,
absent des listes de noms réels), ville réelle avec son fuseau. Aucune donnée d'une personne réelle, aucune
requête réseau. Les pseudos et adresses suggérées dérivent du nom inventé, donc ne visent personne d'existant.
Volontairement ABSENTS (décision du propriétaire, CLAUDE.md) : photo ou visage, téléphone, numéros officiels
(sécurité sociale, pièce d'identité, carte bancaire, IBAN) et adresse postale complète. L'email n'est qu'une
suggestion : l'utilisateur crée la boîte lui-même, à la main.
"""
import re
import secrets
import string
import unicodedata
from datetime import date, timedelta

_rng = secrets.SystemRandom()

# pays -> langue, villes (nom, fuseau), prénoms (f, m), noms, fournisseurs d'email courants
COUNTRIES: dict[str, dict] = {
    "FR": {"label": "France", "lang": "fr",
           "cities": [("Lyon", "Europe/Paris"), ("Nantes", "Europe/Paris"), ("Toulouse", "Europe/Paris"),
                      ("Lille", "Europe/Paris"), ("Rennes", "Europe/Paris"), ("Grenoble", "Europe/Paris"),
                      ("Bordeaux", "Europe/Paris"), ("Montpellier", "Europe/Paris")],
           "f": ["Camille", "Léa", "Manon", "Chloé", "Sarah", "Julie", "Laura", "Pauline", "Marion", "Claire"],
           "m": ["Thomas", "Nicolas", "Julien", "Maxime", "Antoine", "Romain", "Alexandre", "Kevin", "Hugo", "Lucas"],
           "last": ["Martin", "Bernard", "Dubois", "Durand", "Lefebvre", "Moreau", "Laurent", "Simon", "Michel",
                    "Garcia", "Roux", "Fournier", "Girard", "Bonnet", "Mercier"],
           "mail": ["gmail.com", "outlook.fr", "proton.me", "laposte.net"]},
    "BE": {"label": "Belgique", "lang": "fr",
           "cities": [("Liège", "Europe/Brussels"), ("Namur", "Europe/Brussels"), ("Charleroi", "Europe/Brussels"),
                      ("Mons", "Europe/Brussels"), ("Bruxelles", "Europe/Brussels")],
           "f": ["Emma", "Louise", "Marie", "Julie", "Charlotte", "Elise", "Laura", "Sophie"],
           "m": ["Lucas", "Louis", "Noah", "Arthur", "Thomas", "Maxime", "Nicolas", "Simon"],
           "last": ["Peeters", "Janssens", "Maes", "Dubois", "Lambert", "Dupont", "Martin", "Simon", "Leroy",
                    "Renard"],
           "mail": ["gmail.com", "outlook.be", "proton.me", "skynet.be"]},
    "CH": {"label": "Suisse", "lang": "fr",
           "cities": [("Lausanne", "Europe/Zurich"), ("Genève", "Europe/Zurich"), ("Neuchâtel", "Europe/Zurich"),
                      ("Fribourg", "Europe/Zurich"), ("Sion", "Europe/Zurich")],
           "f": ["Laura", "Sarah", "Julie", "Céline", "Léa", "Mélanie", "Chloé", "Emma"],
           "m": ["David", "Daniel", "Nicolas", "Julien", "Luca", "Kevin", "Yann", "Mathieu"],
           "last": ["Müller", "Favre", "Rochat", "Bonvin", "Rey", "Perrin", "Morel", "Gauthier", "Chevalley"],
           "mail": ["gmail.com", "bluewin.ch", "proton.me", "outlook.com"]},
    "CA": {"label": "Canada (Québec)", "lang": "fr",
           "cities": [("Montréal", "America/Toronto"), ("Québec", "America/Toronto"),
                      ("Sherbrooke", "America/Toronto"), ("Gatineau", "America/Toronto")],
           "f": ["Émilie", "Catherine", "Audrey", "Marie-Ève", "Jessica", "Valérie", "Geneviève", "Laurence"],
           "m": ["Alexandre", "Mathieu", "Gabriel", "Samuel", "Olivier", "Jonathan", "Maxime", "Simon"],
           "last": ["Tremblay", "Gagnon", "Roy", "Côté", "Bouchard", "Gauthier", "Morin", "Lavoie", "Fortin",
                    "Gagné"],
           "mail": ["gmail.com", "hotmail.com", "videotron.ca", "proton.me"]},
    "US": {"label": "États-Unis", "lang": "en",
           "cities": [("Portland", "America/Los_Angeles"), ("Denver", "America/Denver"),
                      ("Austin", "America/Chicago"), ("Columbus", "America/New_York"),
                      ("Raleigh", "America/New_York"), ("Minneapolis", "America/Chicago")],
           "f": ["Jessica", "Ashley", "Emily", "Sarah", "Megan", "Rachel", "Lauren", "Amanda", "Hannah"],
           "m": ["Michael", "Matthew", "Joshua", "Ryan", "Tyler", "Brandon", "Justin", "Andrew", "Kyle"],
           "last": ["Smith", "Johnson", "Williams", "Brown", "Miller", "Davis", "Wilson", "Anderson", "Taylor",
                    "Thomas", "Moore", "Clark"],
           "mail": ["gmail.com", "outlook.com", "yahoo.com", "proton.me"]},
    "UK": {"label": "Royaume-Uni", "lang": "en",
           "cities": [("Leeds", "Europe/London"), ("Bristol", "Europe/London"), ("Manchester", "Europe/London"),
                      ("Sheffield", "Europe/London"), ("Nottingham", "Europe/London")],
           "f": ["Emily", "Sophie", "Charlotte", "Hannah", "Lucy", "Amy", "Rebecca", "Chloe"],
           "m": ["Oliver", "Jack", "Harry", "James", "Thomas", "Daniel", "Samuel", "Joseph"],
           "last": ["Smith", "Jones", "Taylor", "Brown", "Williams", "Wilson", "Evans", "Wright", "Walker",
                    "Hughes"],
           "mail": ["gmail.com", "outlook.com", "yahoo.co.uk", "proton.me"]},
    "DE": {"label": "Allemagne", "lang": "de",
           "cities": [("Leipzig", "Europe/Berlin"), ("Hamburg", "Europe/Berlin"), ("Köln", "Europe/Berlin"),
                      ("Freiburg", "Europe/Berlin"), ("Dresden", "Europe/Berlin")],
           "f": ["Julia", "Lena", "Anna", "Laura", "Sarah", "Katharina", "Lisa", "Hannah"],
           "m": ["Lukas", "Jonas", "Felix", "Maximilian", "Tobias", "Jan", "Florian", "Niklas"],
           "last": ["Müller", "Schmidt", "Schneider", "Fischer", "Weber", "Meyer", "Wagner", "Becker", "Hoffmann",
                    "Schulz"],
           "mail": ["gmail.com", "web.de", "gmx.de", "proton.me"]},
    "ES": {"label": "Espagne", "lang": "es",
           "cities": [("Valencia", "Europe/Madrid"), ("Sevilla", "Europe/Madrid"), ("Zaragoza", "Europe/Madrid"),
                      ("Bilbao", "Europe/Madrid"), ("Málaga", "Europe/Madrid")],
           "f": ["Lucía", "María", "Paula", "Laura", "Marta", "Andrea", "Sara", "Elena"],
           "m": ["Pablo", "Javier", "Alejandro", "Daniel", "Sergio", "Carlos", "Adrián", "Álvaro"],
           "last": ["García", "Fernández", "González", "Rodríguez", "López", "Martínez", "Sánchez", "Pérez",
                    "Gómez", "Ruiz"],
           "mail": ["gmail.com", "hotmail.es", "outlook.es", "proton.me"]},
}

# métier, études et centres d'intérêt : textes par langue, choisis ensemble pour rester cohérents
_PROFILES = {
    "fr": {
        "jobs": [("Technicienne de laboratoire", "Technicien de laboratoire", "BTS analyses de biologie médicale"),
                 ("Comptable", "Comptable", "DCG comptabilité et gestion"),
                 ("Graphiste indépendante", "Graphiste indépendant", "Licence arts appliqués"),
                 ("Infirmière", "Infirmier", "Diplôme d'État infirmier"),
                 ("Professeure des écoles", "Professeur des écoles", "Master MEEF"),
                 ("Chargée de logistique", "Chargé de logistique", "DUT gestion logistique et transport"),
                 ("Développeuse web", "Développeur web", "Licence pro développement web")],
        "interests": ["randonnée", "photographie de paysage", "cuisine végétarienne", "jeux de société",
                      "course à pied", "jardinage", "jazz", "escalade", "lecture de polars", "vélo",
                      "bricolage", "séries policières", "astronomie amateur", "café de spécialité"],
        "bio": "{job} à {city}. {i0} et {i1} le week-end.",
        "background": "Née en {year} à {city}. {studies}, puis {job_l} depuis {since} ans.",
        "background_m": "Né en {year} à {city}. {studies}, puis {job_l} depuis {since} ans.",
    },
    "en": {
        "jobs": [("Lab technician", "Lab technician", "Associate degree in biology"),
                 ("Accountant", "Accountant", "BSc in Accounting"),
                 ("Freelance graphic designer", "Freelance graphic designer", "BA in Graphic Design"),
                 ("Nurse", "Nurse", "BSc in Nursing"),
                 ("Elementary school teacher", "Elementary school teacher", "BA in Education"),
                 ("Logistics coordinator", "Logistics coordinator", "BSc in Supply Chain Management"),
                 ("Web developer", "Web developer", "BSc in Computer Science")],
        "interests": ["hiking", "landscape photography", "vegetarian cooking", "board games", "running",
                      "gardening", "jazz", "climbing", "crime novels", "cycling", "woodworking",
                      "true crime podcasts", "amateur astronomy", "specialty coffee"],
        "bio": "{job} in {city}. Into {i0} and {i1}.",
        "background": "Born in {year}, grew up around {city}. {studies}, {job_l} for {since} years.",
        "background_m": "Born in {year}, grew up around {city}. {studies}, {job_l} for {since} years.",
    },
    "de": {
        "jobs": [("Laborantin", "Laborant", "Ausbildung als Biologielaborant"),
                 ("Buchhalterin", "Buchhalter", "Ausbildung zum Steuerfachangestellten"),
                 ("Freie Grafikdesignerin", "Freier Grafikdesigner", "B.A. Kommunikationsdesign"),
                 ("Krankenpflegerin", "Krankenpfleger", "Ausbildung in der Pflege"),
                 ("Grundschullehrerin", "Grundschullehrer", "Lehramtsstudium"),
                 ("Logistikkoordinatorin", "Logistikkoordinator", "Ausbildung Kaufmann für Spedition"),
                 ("Webentwicklerin", "Webentwickler", "B.Sc. Informatik")],
        "interests": ["Wandern", "Landschaftsfotografie", "vegetarisch kochen", "Brettspiele", "Laufen",
                      "Gärtnern", "Jazz", "Klettern", "Krimis", "Radfahren", "Heimwerken", "Astronomie"],
        "bio": "{job} in {city}. {i0} und {i1} am Wochenende.",
        "background": "Geboren {year} in {city}. {studies}, seit {since} Jahren {job_l}.",
        "background_m": "Geboren {year} in {city}. {studies}, seit {since} Jahren {job_l}.",
    },
    "es": {
        "jobs": [("Técnica de laboratorio", "Técnico de laboratorio", "Grado superior en laboratorio clínico"),
                 ("Contable", "Contable", "Grado en Administración y Dirección de Empresas"),
                 ("Diseñadora gráfica autónoma", "Diseñador gráfico autónomo", "Grado en Diseño"),
                 ("Enfermera", "Enfermero", "Grado en Enfermería"),
                 ("Maestra de primaria", "Maestro de primaria", "Grado en Magisterio"),
                 ("Coordinadora de logística", "Coordinador de logística", "Grado superior en transporte y logística"),
                 ("Desarrolladora web", "Desarrollador web", "Grado en Ingeniería Informática")],
        "interests": ["senderismo", "fotografía de paisajes", "cocina vegetariana", "juegos de mesa", "correr",
                      "jardinería", "jazz", "escalada", "novela negra", "ciclismo", "bricolaje", "astronomía"],
        "bio": "{job} en {city}. {i0} y {i1} los fines de semana.",
        "background": "Nacida en {year} en {city}. {studies}, {since} años como {job_l}.",
        "background_m": "Nacido en {year} en {city}. {studies}, {since} años como {job_l}.",
    },
}


# Noms de famille INVENTÉS, syllabe par syllabe, selon la langue : plausibles mais absents des listes de noms
# réels (les listes "last" ci-dessus ne servent plus qu'à écarter un nom existant tiré par hasard).
# Un prénom courant seul n'identifie personne ; c'est le couple prénom + nom courant qui désignait de vraies
# personnes (homonymes) et des adresses email déjà prises.
_SYLLABLES = {
    "fr": (["B", "C", "D", "F", "G", "L", "M", "N", "P", "R", "S", "T", "V", "Br", "Ch", "Gr", "Tr", "Pl", "Fl"],
           ["a", "e", "i", "o", "ou", "au", "é", "an", "on"],
           ["l", "r", "v", "n", "s", "d", "t", "m"],
           ["ard", "eau", "ier", "in", "et", "ac", "ot", "and", "ois", "elle", "ens", "aud", "enet", "ouin"]),
    "en": (["B", "C", "D", "H", "M", "P", "R", "W", "St", "Th", "Br", "Gl", "Cr", "Fl"],
           ["a", "e", "i", "o", "u", "ea", "oo", "ar", "or"],
           ["l", "r", "n", "s", "d", "t", "m", "v"],
           ["ton", "ley", "field", "wood", "more", "by", "well", "ford", "ham", "fell", "worth", "brook"]),
    "de": (["B", "D", "F", "G", "H", "K", "L", "M", "R", "S", "W", "Br", "Kr", "Sch", "St", "Pf"],
           ["a", "e", "i", "o", "u", "ei", "au", "ü", "ö", "ä"],
           ["l", "r", "n", "s", "d", "t", "m", "b"],
           ["mann", "berg", "er", "hof", "feld", "bach", "ner", "ling", "rich", "stein", "hardt", "wald"]),
    "es": (["B", "C", "D", "G", "L", "M", "N", "P", "R", "S", "T", "V", "Br", "Cr", "Fr"],
           ["a", "e", "i", "o", "u", "ue"],
           ["l", "r", "n", "s", "d", "t", "m", "c"],
           ["ez", "ano", "ero", "illa", "ado", "edo", "ales", "uena", "ondo", "ares", "iño"]),
}


VOWELS = "aeiouyéèêëàâäîïôöûüùñ"


def invented_surname(lang: str, avoid: set[str] = frozenset()) -> str:
    onsets, vowels, middles, endings = _SYLLABLES[lang]
    known = {_ascii(n) for c in COUNTRIES.values() for n in c["last"]} | {_ascii(a) for a in avoid}
    while True:
        name = _rng.choice(onsets) + _rng.choice(vowels)
        if _rng.random() < 0.5:  # deux ou trois syllabes
            name += _rng.choice(middles) + _rng.choice(vowels)
        ending = _rng.choice(endings)
        if name[-1] in VOWELS and ending[0] in VOWELS:  # « Fe » + « ier » -> « Fel » + « ier »
            name += _rng.choice(middles)
        name = (name + ending)[:1].upper() + (name + ending)[1:].lower()
        plain = _ascii(name)
        if (4 <= len(name) <= 12 and plain not in known
                and not re.search(f"[{VOWELS}]{{3}}", plain)):  # jamais trois voyelles d'affilée
            return name

FIELDS = ("gender", "first_name", "last_name", "birth_date", "city", "job", "studies", "background",
          "interests", "bio", "usernames", "email_suggestions", "password")


def _ascii(text: str) -> str:
    """« Léa Côté » -> « lea cote » : pour les pseudos et adresses."""
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower().replace(" ", "")


def _usernames(first: str, last: str, year: int, interest: str) -> list[str]:
    f, l, y = _ascii(first).replace("-", ""), _ascii(last).replace("-", ""), str(year)
    word = _ascii(interest.split(maxsplit=1)[0])[:8]
    out = [f"{f}.{l}", f"{f}{l[:1]}{y[2:]}", f"{f[:1]}{l}{_rng.randint(10, 99)}", f"{f}_{word}",
           f"{l}{f[:3]}{_rng.randint(1, 9)}"]
    return list(dict.fromkeys(out))


def password(length: int = 20) -> str:
    """Mot de passe fort, généré localement (à ranger dans un gestionnaire, jamais réutilisé)."""
    alphabet = string.ascii_letters + string.digits + "-_.!?@#%"
    while True:
        pw = "".join(_rng.choice(alphabet) for _ in range(length))
        if (any(c.islower() for c in pw) and any(c.isupper() for c in pw) and any(c.isdigit() for c in pw)
                and any(not c.isalnum() for c in pw)):
            return pw


def generate(country: str = "FR", keep: dict | None = None, today: date | None = None) -> dict:
    """Identité complète et cohérente ; `keep` impose des champs déjà choisis (régénérer un seul champ)."""
    country = country.upper()
    if country not in COUNTRIES:
        raise ValueError(f"pays non pris en charge : {country}")
    c, keep, today = COUNTRIES[country], dict(keep or {}), today or date.today()
    texts = _PROFILES[c["lang"]]
    gender = keep.get("gender") if keep.get("gender") in ("f", "m") else _rng.choice(("f", "m"))
    first = keep.get("first_name") or _rng.choice(c[gender])
    last = keep.get("last_name") or invented_surname(c["lang"])
    try:
        birth = date.fromisoformat(keep["birth_date"])
    except (KeyError, TypeError, ValueError):
        birth = today - timedelta(days=_rng.randint(24 * 365, 52 * 365))
    age = today.year - birth.year - ((today.month, today.day) < (birth.month, birth.day))
    city, tz = next(((n, z) for n, z in c["cities"] if n == keep.get("city")), None) or _rng.choice(c["cities"])
    job_f, job_m, studies = _rng.choice(texts["jobs"])
    job = keep.get("job") or (job_f if gender == "f" else job_m)
    studies = keep.get("studies") or studies
    interests = keep.get("interests") or _rng.sample(texts["interests"], 3)
    since = max(1, min(age - 22, _rng.randint(2, 12)))
    background = keep.get("background") or texts["background" if gender == "f" else "background_m"].format(
        year=birth.year, city=city, studies=studies, job_l=job[:1].lower() + job[1:], since=since)
    # majuscule seulement quand le centre d'intérêt ouvre la phrase (« Jazz et … » mais « Into jazz and … »)
    i0 = interests[0][:1].upper() + interests[0][1:] if ". {i0}" in texts["bio"] else interests[0]
    bio_template = texts["bio"]
    if len(interests) == 1:
        for conjunction in (" et ", " and ", " und ", " y "):
            bio_template = bio_template.replace(conjunction + "{i1}", "")
    bio = keep.get("bio") or bio_template.format(job=job, city=city, i0=i0, i1=interests[-1])
    usernames = keep.get("usernames") or _usernames(first, last, birth.year, interests[0])
    local = [_ascii(f"{first}.{last}"), _ascii(f"{first}{last}{birth.year % 100:02d}")]
    return {
        "country": country, "country_label": c["label"], "language": c["lang"], "timezone": tz,
        "gender": gender, "first_name": first, "last_name": last, "birth_date": birth.isoformat(), "age": age,
        "city": city, "job": job, "studies": studies, "background": background, "interests": list(interests),
        "bio": bio, "usernames": list(usernames),
        "email_suggestions": [f"{name}@{provider}" for name in local[:2] for provider in c["mail"][:2]],
        "password": keep.get("password") or password(),
    }

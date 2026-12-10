"""Exclusions par module, appliquées aussi aux résultats déjà collectés."""

# HudsonRock est une base de fuites. StackOverflow cherche par nom affiché partiel.
WMN_EXCLUDED = {"HudsonRock", "StackOverflow", "Stack Exchange", "StackExchange"}
# Maigret : faux positifs systématiques ou page sans profil exploitable.
MAIGRET_EXCLUDED = {"Fredmiranda", "Coderwall", "FilmWeb", "RubyGems"}

EXCLUDED_SITES = {
    "wmn": WMN_EXCLUDED,
    "wmn_all": WMN_EXCLUDED,
    "maigret": MAIGRET_EXCLUDED,
    "maigret_all": MAIGRET_EXCLUDED,
}


def excluded_site(module: str, platform: str) -> bool:
    # Les observations peuvent agréger plusieurs sources ; un pivot suffixe le nom du module.
    return any(platform in EXCLUDED_SITES.get(source.split(" · ", 1)[0], ())
               for source in module.split(", "))

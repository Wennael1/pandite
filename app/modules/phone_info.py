"""Infos hors ligne sur le numéro (bibliothèque phonenumbers) : opérateur d'origine, type de ligne, zone, fuseaux,
et alerte « numéro d'exemple / fictif ».

« Valide » au sens de phonenumbers veut seulement dire « conforme au plan de numérotation » : environ 16 %
des 06/07 valides ne sont attribués à aucun opérateur (voir phone_arcep). L'opérateur donné ici est celui
de la table du préfixe, faux si le numéro a été porté ou s'il appartient à un MVNO.
"""
from __future__ import annotations

import httpx
import phonenumbers
from phonenumbers import carrier, geocoder, timezone

from app.core.models import InputType, Query, Result
from app.core.registry import module

PNT = phonenumbers.PhoneNumberType
LINE_TYPES = {
    PNT.MOBILE: "mobile",
    PNT.FIXED_LINE: "fixe",
    PNT.FIXED_LINE_OR_MOBILE: "fixe ou mobile",
    PNT.TOLL_FREE: "numéro gratuit",
    PNT.PREMIUM_RATE: "surtaxé",
    PNT.SHARED_COST: "coût partagé",
    PNT.VOIP: "VoIP",
    PNT.PERSONAL_NUMBER: "numéro personnel",
    PNT.PAGER: "bipeur",
    PNT.UAN: "UAN",
    PNT.VOICEMAIL: "messagerie vocale",
}

# Plages réservées par l'ARCEP à la fiction audiovisuelle (6 blocs de 10 000 numéros, jamais attribués),
# en numérotation nationale à 10 chiffres. 06 39 98 est hors du plan +33 pour phonenumbers (préfixe de Mayotte) :
# on le reconnaît aussi derrière +262.
FICTION_PREFIXES = ("019900", "026191", "035301", "046571", "053649", "063998")

# Indicatifs dont la numérotation nationale suit le plan français (« 0 » + numéro national)
FR_PLAN_CODES = {33, 262, 508, 590, 594, 596}

# Numéros « bateau » très utilisés en exemple (formulaires, tutoriels), en plus de ceux de phonenumbers
COMMON_EXAMPLES = {"0612345678", "0123456789", "0102030405", "0601020304", "0600000000", "0606060606"}


def national_fr(num: phonenumbers.PhoneNumber) -> str | None:
    """Numéro national à 10 chiffres du plan français (0X XX XX XX XX), ou None hors France / DOM."""
    if num.country_code not in FR_PLAN_CODES:
        return None
    nat = str(num.national_number)
    if num.country_code == 508:  # Saint-Pierre-et-Miquelon : +508 41 23 45 = 05 08 41 23 45
        nat = "508" + nat
    return "0" + nat if len(nat) == 9 else None


def example_reason(num: phonenumbers.PhoneNumber) -> str | None:
    """Pourquoi ce numéro est un numéro d'exemple ou fictif (None s'il ne l'est pas)."""
    nat = national_fr(num)
    if nat and nat.startswith(FICTION_PREFIXES):
        return "plage réservée par l'ARCEP à la fiction (films, séries) : jamais attribuée"
    region = phonenumbers.region_code_for_number(num)
    if region:
        for t in (None, *LINE_TYPES):
            ex = phonenumbers.example_number(region) if t is None else phonenumbers.example_number_for_type(region, t)
            if ex is not None and ex.country_code == num.country_code and ex.national_number == num.national_number:
                return "numéro d'exemple de la bibliothèque phonenumbers (utilisé dans les tutoriels)"
    if nat in COMMON_EXAMPLES:
        return "numéro d'exemple très courant (formulaires, tutoriels)"
    return None


def is_example(num: phonenumbers.PhoneNumber) -> bool:
    return example_reason(num) is not None


@module(name="phone_info", inputs={InputType.PHONE}, timeout=5,
        description="Infos hors ligne : opérateur d'origine, type de ligne, zone, fuseaux, numéro d'exemple")
async def run(query: Query, client: httpx.AsyncClient) -> list[Result]:
    num = phonenumbers.parse(query.value)
    fmt = phonenumbers.PhoneNumberFormat
    reason = example_reason(num)
    data = {
        "international": phonenumbers.format_number(num, fmt.INTERNATIONAL),
        "national": phonenumbers.format_number(num, fmt.NATIONAL),
        "e164": query.value,
        "region": phonenumbers.region_code_for_number(num),
        "zone": geocoder.description_for_number(num, "fr") or None,
        # opérateur à qui le préfixe a été attribué selon phonenumbers : faux si le numéro a été porté (ou MVNO)
        "operateur_origine": carrier.name_for_number(num, "fr") or None,
        "line_type": LINE_TYPES.get(phonenumbers.number_type(num), "inconnu"),
        "timezones": [tz for tz in timezone.time_zones_for_number(num) if tz != "Etc/Unknown"],
        "is_example": reason is not None,
    }
    if reason:
        data["alerte"] = f"Numéro d'exemple ou fictif : {reason}"
    if data["operateur_origine"]:
        data["note"] = "Opérateur d'origine (avant portabilité), d'après le préfixe : pas forcément l'opérateur actuel"
    # Numéro conforme au plan de numérotation (parse_input refuse les invalides) : cela ne prouve PAS
    # qu'il est attribué ni utilisé. exists=True = « fiche disponible », category info : jamais un compte.
    return [Result(module="phone_info", platform="Numéro (phonenumbers)", exists=True, category="info", data=data)]

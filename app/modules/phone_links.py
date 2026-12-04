"""Téléphone : liens à ouvrir soi-même (aucune requête envoyée par l'outil).

- Messageries : wa.me, t.me/+num, signal.me. C'est le visiteur qui ouvre l'application avec SON compte ;
  l'outil ne vérifie rien (la page web de t.me est la même pour tous les numéros).
- Moteurs et dorks : toutes les écritures du numéro (+33 6…, 06 …, 06.…, 0033…) entre guillemets, en OU.
- Annuaires inversés et signalements légaux : app/resources/phone_directories.json (modifiable sans code).
Tous les résultats ont exists=None : ce sont des pistes, pas des comptes.
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote_plus

import httpx
import phonenumbers

from app.core.models import InputType, Query, Result
from app.core.registry import module
from app.modules.phone_info import national_fr

DIRECTORIES = Path(__file__).resolve().parent.parent / "resources" / "phone_directories.json"
MESSAGING_NOTE = "ouvre l'application avec ton propre compte ; aucune vérification par l'outil"


def variants(num: phonenumbers.PhoneNumber) -> list[str]:
    """Écritures courantes du numéro, sans doublon (ex. +33 6 12 34 56 78, 06 12 34 56 78, 0612345678, 06.12.34.56.78…)."""
    fmt = phonenumbers.PhoneNumberFormat
    e164 = phonenumbers.format_number(num, fmt.E164)
    intl = phonenumbers.format_number(num, fmt.INTERNATIONAL)
    national = phonenumbers.format_number(num, fmt.NATIONAL)
    out = [intl, national, e164, "00" + e164[1:]]
    nat = national_fr(num)
    if nat:
        pairs = [nat[i:i + 2] for i in range(0, 10, 2)]
        out[1:1] = [" ".join(pairs), nat, ".".join(pairs), "-".join(pairs)]
    else:
        out.append("".join(ch for ch in national if ch.isdigit()))
    seen: list[str] = []
    for v in out:
        if v and v not in seen:
            seen.append(v)
    return seen


@lru_cache(maxsize=1)
def _directories() -> list[dict]:
    try:
        return json.loads(DIRECTORIES.read_text(encoding="utf-8")).get("directories", [])
    except (OSError, ValueError):
        return []


def links(num: phonenumbers.PhoneNumber) -> list[tuple[str, str, str, str | None]]:
    """(catégorie, libellé, url, note)."""
    e164 = phonenumbers.format_number(num, phonenumbers.PhoneNumberFormat.E164)
    digits = e164[1:]
    nat = national_fr(num) or "".join(ch for ch in phonenumbers.format_number(
        num, phonenumbers.PhoneNumberFormat.NATIONAL) if ch.isdigit())
    vs = variants(num)
    any_of = " OR ".join(f'"{v}"' for v in vs)
    q = quote_plus(any_of)

    def google(expr: str) -> str:
        return f"https://www.google.com/search?q={quote_plus(expr)}"

    out: list[tuple[str, str, str, str | None]] = [
        ("Messageries", "WhatsApp", f"https://wa.me/{digits}", MESSAGING_NOTE),
        ("Messageries", "Telegram", f"https://t.me/+{digits}", MESSAGING_NOTE),
        ("Messageries", "Signal", f"https://signal.me/#p/+{digits}", MESSAGING_NOTE),
        ("Moteurs", "Google (toutes les écritures)", f"https://www.google.com/search?q={q}", None),
        ("Moteurs", "Bing (toutes les écritures)", f"https://www.bing.com/search?q={q}", None),
        ("Moteurs", "DuckDuckGo (toutes les écritures)", f"https://duckduckgo.com/?q={q}", None),
        ("Dorks", "Facebook", google(f"site:facebook.com ({any_of})"), None),
        ("Dorks", "LinkedIn", google(f"site:linkedin.com ({any_of})"), None),
        ("Dorks", "Documents PDF / Word / Excel", google(f"({any_of}) (filetype:pdf OR filetype:doc OR filetype:docx OR filetype:xls)"), None),
        ("Entreprises", "Annuaire des entreprises / societe.com",
         google(f"(site:annuaire-entreprises.data.gouv.fr OR site:societe.com) ({any_of})"), None),
    ]
    if num.country_code == 33:
        out.insert(8, ("Dorks", "Leboncoin", google(f"site:leboncoin.fr ({any_of})"), None))
    for d in _directories():
        countries = d.get("countries") or []
        if countries and num.country_code not in countries:
            continue
        url = d["url"].format(national=nat, e164=quote_plus(e164), digits=digits)
        out.append((d.get("category", "Annuaires"), d["label"], url, d.get("note")))
    if nat.startswith("08") or (len(nat) == 4 and nat[0] == "3"):
        out.append(("Signalements", "SurMaFacture (ex-infosva) : éditeur d'un numéro surtaxé",
                    "https://www.surmafacture.fr/", "saisir le numéro sur le site"))
    return out


@module(name="phone_links", inputs={InputType.PHONE}, timeout=5,
        description="Téléphone : liens à ouvrir (WhatsApp, Telegram, Signal, moteurs multi-formats, annuaires inversés)")
async def run(query: Query, client: httpx.AsyncClient) -> list[Result]:
    num = phonenumbers.parse(query.value)
    return [
        Result(module="phone_links", platform=label, exists=None, url=url, category="link",
               data={"kind": "search_link", "category": cat, **({"note": note} if note else {})})
        for cat, label, url, note in links(num)
    ]

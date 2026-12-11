"""Détection et normalisation de l'entrée utilisateur.

Ordre de détection automatique (le premier type dont l'analyse réussit gagne) :
email > IP > URL de profil (-> pseudo) > URL ou domaine connu (-> domaine) > @pseudo
> SIREN / SIRET (clé de Luhn valide) > téléphone > nom (+ mot-clé) > pseudo.

SIREN / SIRET : 9 ou 14 chiffres, collés ou groupés 3-3-3(-5), clé de Luhn vérifiée. Un numéro de téléphone
saisi avec son 0 (10 chiffres), en +33 ou groupé par deux n'est jamais lu comme SIREN ; seul un numéro collé
à 9 chiffres sans 0 initial dont la clé de Luhn tombe juste (1 cas sur 10) est pris pour un SIREN :
forcer « Téléphone » dans ce cas.
"""
from __future__ import annotations

import ipaddress
import json
import re
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit

import phonenumbers

from app.core.models import InputType, Query

RESOURCES = Path(__file__).resolve().parent.parent / "resources"

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
USERNAME_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
PHONE_CHARS_RE = re.compile(r"^\+?[\d\s.()-]{6,}$")
DOMAIN_RE = re.compile(r"^(?=.{4,253}$)([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{0,62}$")
# un mot de nom : lettres (accents compris), reliées par tiret ou apostrophe
WORD_RE = re.compile(r"^[^\W\d_]+(?:['’-][^\W\d_]+)*$")
# SIREN / SIRET : chiffres collés, ou groupés 3-3-3(-5) comme dans les registres (espaces insécables compris) ;
# « 6 12 34 56 78 » (groupement d'un téléphone) n'en est donc pas un
COMPANY_ID_RE = re.compile(r"^(?:\d{9}|\d{14}|\d{3}[ \u00a0\u202f]\d{3}[ \u00a0\u202f]\d{3}(?:[ \u00a0\u202f]\d{5})?)$")
DIGITS_SPACES_RE = re.compile(r"^[\d \u00a0\u202f]+$")
HOSTLIKE_RE = re.compile(r"^[a-z0-9.-]+\.[a-z]{2,}/", re.I)  # « x.com/johndoe » sans http://
ICAO24_RE = re.compile(r"[0-9a-f]{6}", re.ASCII | re.I)
AIRCRAFT_REG_RE = re.compile(r"(?:[A-Z0-9]{1,3}-[A-Z0-9]{1,5}|[A-Z][A-Z0-9]{1,7})", re.ASCII)
AIRCRAFT_AUTO_RE = re.compile(r"(?:F-[A-Z]{4}|N[1-9][0-9]{0,4}[A-HJ-NP-Z]{0,2})")

# segments d'URL qui précèdent le pseudo (linkedin.com/in/x, reddit.com/user/x…)
PROFILE_PREFIXES = {"user", "users", "u", "in", "profile", "profiles", "people", "channel", "c",
                    "member", "members", "author"}
EXTRA_PROFILE_HOSTS = {"linkedin.com", "facebook.com", "instagram.com", "x.com", "twitter.com", "t.me", "github.com"}


@lru_cache(maxsize=1)
def tlds() -> frozenset[str]:
    """Extensions de domaine officielles (liste IANA embarquée)."""
    lines = (RESOURCES / "tlds.txt").read_text(encoding="ascii").splitlines()
    return frozenset(line.strip().lower() for line in lines if line and not line.startswith("#"))


@lru_cache(maxsize=1)
def profile_hosts() -> frozenset[str]:
    """Sites dont les URLs de profil désignent un pseudo : hôtes des données WhatsMyName + quelques grands réseaux."""
    hosts = set(EXTRA_PROFILE_HOSTS)
    for site in json.loads((RESOURCES / "wmn-data.json").read_text(encoding="utf-8"))["sites"]:
        url = site.get("uri_pretty") or site["uri_check"]
        if "{account}" not in urlsplit(url).path:
            continue  # pseudo en paramètre ou en sous-domaine : pas une URL de profil classique
        host = (urlsplit(url).hostname or "").removeprefix("www.")
        if host:
            hosts.add(host)
    return frozenset(hosts)


def _as_ip(raw: str) -> str | None:
    try:
        return str(ipaddress.ip_address(raw))
    except ValueError:
        return None


def _split_url(raw: str) -> tuple[str, list[str]]:
    """« https://www.GitHub.com/JohnDoe/ » -> (« github.com », [« JohnDoe »])."""
    if "://" not in raw:
        raw = "https://" + raw
    parts = urlsplit(raw)
    host = (parts.hostname or "").lower().rstrip(".").removeprefix("www.")
    return host, [seg for seg in parts.path.split("/") if seg]


def _username_from_url(raw: str) -> str | None:
    host, segs = _split_url(raw)
    if host not in profile_hosts() or not segs:
        return None
    if len(segs) >= 2 and segs[0].lower() in PROFILE_PREFIXES:
        segs = segs[1:]
    candidate = segs[0].removeprefix("@")
    return candidate if USERNAME_RE.match(candidate) else None


# extensions génériques assez courantes pour deviner un domaine ; les extensions de marque
# (.dupont, .bmw…) en sont exclues sinon « jean.dupont » passerait pour un domaine
COMMON_GTLDS = {"com", "net", "org", "info", "biz", "edu", "gov", "int", "io", "dev", "app", "ai", "co", "me",
                "tv", "xyz", "online", "site", "tech", "store", "shop", "blog", "cloud", "eu", "asia", "pro",
                "name", "mobi", "page", "art", "agency", "studio", "network", "social", "email", "news"}


def _is_bare_domain(raw: str) -> bool:
    """Domaine nu deviné : extension de pays (2 lettres) ou générique courante, et présente dans la liste IANA."""
    host = raw.lower().rstrip(".")
    if not DOMAIN_RE.match(host):
        return False
    tld = host.rsplit(".", 1)[1]
    return tld in tlds() and (len(tld) == 2 or tld in COMMON_GTLDS)


def luhn_ok(digits: str) -> bool:
    total = 0
    for i, c in enumerate(reversed(digits)):
        d = int(c) * (2 if i % 2 else 1)
        total += d - 9 if d > 9 else d
    return total % 10 == 0


LA_POSTE_SIREN = "356000000"


def company_id(raw: str) -> str | None:
    """« 380 129 866 » -> « 380129866 » ; SIREN (9) ou SIRET (14) dont la clé de Luhn est valide, sinon None.

    Exception connue (vérifiée le 2026-12-09 sur l'API Recherche d'entreprises) : les établissements de
    La Poste (SIREN 356000000) ont des SIRET hors Luhn (ex. 35600000071120) ; pour eux, la somme des
    chiffres est un multiple de 5.
    """
    if not COMPANY_ID_RE.match(raw):
        return None
    digits = re.sub(r"\s", "", raw)
    if len(digits) not in (9, 14) or not luhn_ok(digits[:9]):
        return None
    if len(digits) == 14 and not luhn_ok(digits):
        if not (digits.startswith(LA_POSTE_SIREN) and sum(map(int, digits)) % 5 == 0):
            return None
    return digits


def _parse_company(raw: str) -> Query:
    """SIREN / SIRET (clé vérifiée) ou, type choisi explicitement, nom d'entreprise libre."""
    digits = company_id(raw)
    if digits:
        return Query(raw=raw, type=InputType.COMPANY, value=digits, siren=digits[:9],
                     siret=digits if len(digits) == 14 else None)
    if DIGITS_SPACES_RE.match(raw):
        raise ValueError("SIREN / SIRET invalide : 9 ou 14 chiffres avec une clé de contrôle correcte")
    name = " ".join(raw.split())
    if len(name) < 2 or not any(ch.isalpha() for ch in name):
        raise ValueError("nom d'entreprise invalide : au moins deux caractères dont une lettre")
    return Query(raw=raw, type=InputType.COMPANY, value=name[:200])


def _parse_phone(raw: str, region: str) -> Query:
    try:
        num = phonenumbers.parse(raw, region)
    except phonenumbers.NumberParseException as e:
        raise ValueError(f"numéro de téléphone invalide : {e}") from e
    if not phonenumbers.is_valid_number(num):
        raise ValueError("numéro de téléphone invalide")
    return Query(
        raw=raw,
        type=InputType.PHONE,
        value=phonenumbers.format_number(num, phonenumbers.PhoneNumberFormat.E164),
        phone_country_code=num.country_code,
        phone_national=str(num.national_number),
    )


def _parse_name(raw: str, allow_single: bool = False) -> Query:
    """« Jean Dupont » ; mot-clé après une virgule (« Jean Dupont, Lyon ») ou dès un mot non alphabétique (« Jean Dupont 1990 »).

    `allow_single` (type « Nom » choisi explicitement) accepte un nom ou prénom seul — plus de bruit,
    donc réservé au choix manuel, pas à la détection automatique.
    """
    head, _, after_comma = raw.partition(",")
    name_words: list[str] = []
    extra: list[str] = []
    for w in head.split():
        (name_words if WORD_RE.match(w) and not extra else extra).append(w)
    minimum = 1 if allow_single else 2
    if len(name_words) < minimum:
        raise ValueError("nom invalide : au moins un prénom et un nom, en lettres" if not allow_single
                         else "nom invalide : au moins un mot en lettres")
    keyword = " ".join(extra + after_comma.split()) or None
    return Query(raw=raw, type=InputType.NAME, value=" ".join(name_words), keyword=keyword)


def _parse_as(kind: InputType, raw: str, region: str, allow_single: bool = False) -> Query:
    if kind is InputType.EMAIL:
        if not EMAIL_RE.match(raw):
            raise ValueError("adresse email invalide")
        return Query(raw=raw, type=kind, value=raw.lower())
    if kind is InputType.PHONE:
        return _parse_phone(raw, region)
    if kind in (InputType.IP, InputType.DOMAIN):
        # le type « domain » accepte aussi une IP : un seul bouton « Domaine / IP » côté interface
        ip = _as_ip(raw)
        if ip:
            return Query(raw=raw, type=InputType.IP, value=ip)
        if kind is InputType.IP:
            raise ValueError("adresse IP invalide")
        host, _ = _split_url(raw)
        if not DOMAIN_RE.match(host):
            raise ValueError("nom de domaine invalide")
        return Query(raw=raw, type=kind, value=host)
    if kind is InputType.NAME:
        return _parse_name(raw, allow_single=allow_single)
    if kind is InputType.COMPANY:
        return _parse_company(raw)
    if kind is InputType.AIRCRAFT:
        address = raw.removeprefix("0x").removeprefix("0X")
        if ICAO24_RE.fullmatch(address):
            return Query(raw=raw, type=kind, value=address.lower())
        if raw.isascii() and AIRCRAFT_REG_RE.fullmatch(raw.upper()):
            return Query(raw=raw, type=kind, value=raw.upper())
        raise ValueError("immatriculation ou adresse ICAO 24 bits invalide (6 chiffres hexadécimaux)")
    username = _username_from_url(raw) if "/" in raw else raw.removeprefix("@")
    if not username or not USERNAME_RE.match(username):
        raise ValueError("pseudo invalide (lettres, chiffres, . _ - ; 64 caractères max)")
    return Query(raw=raw, type=InputType.USERNAME, value=username)


def _candidates(raw: str) -> list[InputType]:
    # URL d'abord : youtube.com/@NASA contient un @ mais n'est pas un email
    if raw.lower().startswith(("http://", "https://")) or HOSTLIKE_RE.match(raw):
        return [InputType.USERNAME, InputType.DOMAIN] if _username_from_url(raw) else [InputType.DOMAIN]
    if "@" in raw and not raw.startswith("@"):
        return [InputType.EMAIL]
    if _as_ip(raw):
        return [InputType.IP]
    if _is_bare_domain(raw):
        return [InputType.DOMAIN]
    if raw.startswith("@"):
        return [InputType.USERNAME]
    kinds = []
    if company_id(raw):  # nom libre d'entreprise : seulement par le type forcé
        kinds.append(InputType.COMPANY)
    if ((len(raw) <= 6 and AIRCRAFT_AUTO_RE.fullmatch(raw)) or
            (raw[:2].lower() == "0x" and ICAO24_RE.fullmatch(raw[2:]))):
        kinds.append(InputType.AIRCRAFT)
    if PHONE_CHARS_RE.match(raw):
        kinds.append(InputType.PHONE)
    if " " in raw or "," in raw:
        kinds.append(InputType.NAME)
    kinds.append(InputType.USERNAME)  # repli : « 123456 » n'est pas un numéro valide, c'est peut-être un pseudo
    return kinds


def parse_input(raw: str, forced: InputType | None = None, region: str = "FR") -> Query:
    """Devine le type sauf si `forced` est donné.

    Ambiguïté connue : « john.dev » est lu comme un domaine (.dev existe) ; forcer « Pseudo » si besoin.
    """
    raw = raw.strip()
    if not raw:
        raise ValueError("entrée vide")
    if forced is not None:
        # type choisi explicitement : on tolère un nom/prénom seul (bruit assumé par l'utilisateur)
        return _parse_as(forced, raw, region, allow_single=True)

    first_error: ValueError | None = None
    for kind in _candidates(raw):
        try:
            return _parse_as(kind, raw, region)
        except ValueError as e:
            first_error = first_error or e
    raise first_error  # type: ignore[misc]

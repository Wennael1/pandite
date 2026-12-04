"""Détection et normalisation de l'entrée utilisateur.

Ordre de détection automatique (le premier type dont l'analyse réussit gagne) :
email > IP > URL de profil (-> pseudo) > URL ou domaine connu (-> domaine) > @pseudo
> téléphone > nom (+ mot-clé) > pseudo.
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
HOSTLIKE_RE = re.compile(r"^[a-z0-9.-]+\.[a-z]{2,}/", re.I)  # « x.com/johndoe » sans http://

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

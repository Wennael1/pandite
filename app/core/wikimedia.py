"""Contact et en-têtes communs aux API Wikimedia."""
import os
import re
from urllib.parse import urlsplit

from app.core.http import PANDITE_UA
from app.core.inputs import DOMAIN_RE
from app.core.sessions import current_session

ACCOUNT = "wikimedia"
ACCOUNTS_URL = "/comptes#wikimedia"
CONTACT_REQUIRED = "Renseignez un contact Wikimedia dans « Mes comptes »."
MAX_CONTACT_LENGTH = 200
INVALID_CONTACT = "Saisissez une adresse email ou une URL HTTPS valide (200 caractères maximum)."
EMAIL_LOCAL = re.compile(r"[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+(?:\.[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+)*")
URI_CHARS = re.compile(r"[A-Za-z0-9:/?#\[\]@!$&'()*+,;=_.~%-]+")
HOST_LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
AUTHORITY = re.compile(rf"(?:{HOST_LABEL}(?:\.{HOST_LABEL})*\.?|\[[0-9a-f:.]+\])(?::[0-9]+)?", re.I)


def validate_contact(raw: str, *, allow_http: bool = False) -> str:
    value = raw.strip(" ")
    if len(raw) > MAX_CONTACT_LENGTH or not value or not value.isascii():
        raise ValueError(INVALID_CONTACT)
    schemes = ("https://", "http://") if allow_http else ("https://",)
    if value.lower().startswith(schemes):
        try:
            url = urlsplit(value)
            url.port  # Valide le port s'il est présent.
        except ValueError:
            raise ValueError(INVALID_CONTACT) from None
        if (AUTHORITY.fullmatch(url.netloc) and URI_CHARS.fullmatch(value)
                and not re.search(r"%(?![0-9a-fA-F]{2})", value)):
            return value
    else:
        local, _, domain = value.partition("@")
        if len(local) <= 64 and EMAIL_LOCAL.fullmatch(local) and DOMAIN_RE.fullmatch(domain.lower()):
            return value
    raise ValueError(INVALID_CONTACT)


def contact_status(value: str | None) -> dict:
    if value is None:
        return {"set": False, "contact": None}
    if not value.lower().startswith("https://"):
        local, domain = value.split("@", 1)
        value = f"{local[:1] if len(local) > 1 else ''}•••@{domain}"
    return {"set": True, "contact": value}


def headers() -> dict[str, str] | None:
    session = current_session()
    contact = session.wikimedia_contact() if session is not None else None
    if contact is None:
        try:
            # Les installations existantes peuvent avoir configuré une URL HTTP.
            contact = validate_contact(os.getenv("PANDITE_CONTACT", ""), allow_http=True)
        except ValueError:
            return None
    # Une URL peut contenir des parenthèses, à protéger dans le commentaire HTTP.
    contact = contact.replace("(", r"\(").replace(")", r"\)")
    return {"Accept": "application/json", "User-Agent": f"{PANDITE_UA} (+{contact})"}

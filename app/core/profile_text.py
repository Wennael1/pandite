"""Extraction d'identifiants dans un texte de profil (bio, description, page archivée). Fonctions pures.

- emails, y compris écrits « nom[at]domaine[dot]com » ; les identifiants fédivers @u@instance sont exclus ;
- pseudos annoncés par « AKA », « alias », « a.k.a. ».
"""
from __future__ import annotations

import re

# « at » seul n'est pas accepté : « my code at github.com » donnait code@github.com
_AT = r"(?:@|\s?[\[\(\{]\s?at\s?[\]\)\}]\s?)"
_DOT = r"(?:\.|\s?[\[\(\{]\s?(?:dot|point)\s?[\]\)\}]\s?)"
EMAIL_RE = re.compile(rf"(?<![@\w.+-])([A-Za-z0-9._%+-]{{1,64}}){_AT}([A-Za-z0-9-]{{1,63}}(?:{_DOT}[A-Za-z0-9-]{{1,63}})*{_DOT}[A-Za-z]{{2,24}})\b",
                      re.I)
# mot-clé entier suivi d'un séparateur : « Akamai » ou « aliasing » ne donnent pas de pseudo
AKA_RE = re.compile(r"\b(?:a\.?k\.?a\.?|alias)(?:\s*[:\-]\s*|\s+)@?([A-Za-z0-9._-]{3,40})", re.I)
# adresses génériques ou relais : jamais une personne (liste unique, aussi utilisée par rdap)
ROLE_LOCALS = {"abuse", "noc", "hostmaster", "postmaster", "privacy", "noreply", "no-reply", "webmaster",
               "support", "domains", "domain", "dns", "admin", "tech", "registrar", "legal", "info", "contact"}
RELAY_DOMAINS = ("contact.gandi.net", "domain-contact.org", "whoisprivacy", "withheldforprivacy", "privacyguardian",
                 "domainsbyproxy", "contactprivacy", "proxy.dreamhost", "anonymised.email", "identity-protect",
                 "whoisproxy", "protecteddomainservices", "privacy", "example.com", "sentry.io", "wixpress.com")


def _norm_domain(d: str) -> str:
    return re.sub(_DOT, ".", d, flags=re.I).lower()


def extract_emails(text: str) -> list[str]:
    out: list[str] = []
    for m in EMAIL_RE.finditer(text or ""):
        start = m.start()
        # @utilisateur@instance (fédivers) : précédé d'un @ collé -> pas un email
        if start > 0 and text[start - 1] == "@":
            continue
        local, domain = m.group(1).lower(), _norm_domain(m.group(2))
        email = f"{local}@{domain}"
        if local in ROLE_LOCALS or any(r in domain for r in RELAY_DOMAINS) or domain.endswith((".png", ".jpg", ".js")):
            continue
        if email not in out:
            out.append(email)
    return out


def extract_aka(text: str) -> list[str]:
    out: list[str] = []
    for m in AKA_RE.finditer(text or ""):
        v = m.group(1).strip("._-")
        if v and v.lower() not in {x.lower() for x in out}:
            out.append(v)
    return out

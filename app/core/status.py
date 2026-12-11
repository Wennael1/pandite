"""Classement côté serveur : cause d'un « inconnu » et catégorie d'un résultat.

L'interface ne devine rien : elle regroupe les inconnus par cause et ne compte comme comptes que
les résultats de catégorie « account ».
"""
from __future__ import annotations

from app.core.models import Result

# infrastructure / renseignements : pas des comptes
INFO_MODULES = {"dns_mx", "crtsh", "ip_info", "phone_info", "phone_arcep", "rdap", "exposure", "site_history",
                "subdomains", "web_fingerprint", "name_companies", "searxng_dorks", "company_registry", "company_gleif",
                "company_ted", "company_boamp", "company_decp", "company_joafe",
                "abuseipdb", "otx", "company_sirene", "epo_ops", "opensky_metadata", "opensky_flights"}
LINK_MODULES = {"name_links", "phone_links", "domain_dorks"}

# (fragment du message d'erreur en minuscules, cause) : le premier qui correspond gagne
# causes : action_required | quota | timeout | outage (panne) | blocked (anti-robot) | network | error
_RULES = [
    ("connexion google requise", "action_required"), ("session google expirée", "action_required"),
    ("clé requise", "action_required"), ("quota", "quota"), ("rate limit", "quota"), ("429", "quota"),
    # panne du site (5xx) : distincte d'un quota (429) et d'un blocage anti-robot (403, CAPTCHA)
    ("http 5", "outage"), ("500 internal", "outage"), ("502", "outage"), ("503", "outage"), ("504", "outage"),
    ("bad gateway", "outage"), ("service unavailable", "outage"), ("panne", "outage"),
    ("temps dépassé", "timeout"), ("timeout", "timeout"), ("timed out", "timeout"), ("délai", "timeout"),
    ("readtimeout", "timeout"), ("waf", "blocked"), ("403", "blocked"), ("captcha", "blocked"),
    ("bot challenge", "blocked"), ("cloudflare", "blocked"), ("réponse ambiguë", "blocked"),
    ("connecterror", "network"), ("connection", "network"), ("curl:", "network"), ("recv failure", "network"),
    ("injoignable", "network"), ("certificate", "network"), ("ssl", "network"), ("remoteprotocolerror", "network"),
]


_ANTI_BOT = ("captcha", "cf-chl", "challenge-platform", "just a moment...", "are you a robot", "perimeterx", "datadome")


def classify_http(status: int | None, body: str = "") -> str | None:
    """Cause d'une réponse HTTP notée au journal : quota (429), panne (5xx), blocage anti-robot (403 ou page
    de défi) ; None pour une réponse ordinaire."""
    if status is None:
        return None
    if status == 429:
        return "quota"
    if status >= 500:
        return "outage"
    low = body[:4000].lower()
    if status == 403 or any(marker in low for marker in _ANTI_BOT):
        return "blocked"
    return None


def classify_error(error: str | None) -> str:
    e = (error or "").lower()
    for fragment, cause in _RULES:
        if fragment in e:
            return cause
    return "error"


def annotate(r: Result, module: str) -> Result:
    """Remplit category et, pour un inconnu, status_detail (si le module ne l'a pas déjà fait)."""
    if r.category is None:
        r.category = ("link" if module in LINK_MODULES or r.data.get("kind") == "search_link"
                      else "info" if module in INFO_MODULES else "account")
    if r.data.get("kind") == "search_link":
        r.status_detail = "info"
    elif r.exists is None and r.status_detail is None:
        r.status_detail = "action_required" if r.data.get("action") == "login_required" else classify_error(r.error)
    return r

"""Classement côté serveur : cause d'un « inconnu » et catégorie d'un résultat.

L'interface ne devine rien : elle regroupe les inconnus par cause et ne compte comme comptes que
les résultats de catégorie « account ».
"""
from __future__ import annotations

from app.core.models import Result

# infrastructure / renseignements : pas des comptes
INFO_MODULES = {"dns_mx", "crtsh", "ip_info", "phone_info", "phone_arcep", "rdap", "exposure", "site_history",
                "subdomains", "web_fingerprint", "name_companies", "searxng_dorks"}  # un module mixte fixe lui-même category
LINK_MODULES = {"name_links", "phone_links", "domain_dorks"}

# (fragment du message d'erreur en minuscules, cause) : le premier qui correspond gagne
_RULES = [
    ("connexion google requise", "action_required"), ("session google expirée", "action_required"),
    ("clé requise", "action_required"), ("quota", "quota"), ("rate limit", "quota"), ("429", "quota"),
    ("temps dépassé", "timeout"), ("timeout", "timeout"), ("timed out", "timeout"), ("délai", "timeout"),
    ("readtimeout", "timeout"), ("waf", "blocked"), ("403", "blocked"), ("captcha", "blocked"),
    ("bot challenge", "blocked"), ("cloudflare", "blocked"), ("réponse ambiguë", "blocked"),
    ("connecterror", "network"), ("connection", "network"), ("curl:", "network"), ("recv failure", "network"),
    ("injoignable", "network"), ("certificate", "network"), ("ssl", "network"), ("remoteprotocolerror", "network"),
]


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
    if r.exists is None and r.status_detail is None:
        r.status_detail = "action_required" if r.data.get("action") == "login_required" else classify_error(r.error)
    return r

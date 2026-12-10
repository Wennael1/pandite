"""Domaines de messageries grand public.

Pour un email chez l'un d'eux, l'infrastructure du domaine (DNS, certificats) décrit le fournisseur,
pas la personne : les modules de domaine ne s'exécutent pas (gain de temps, pas de bruit).
Un domaine saisi directement (type « domaine ») est toujours analysé.
"""
from ipaddress import ip_address

WEBMAIL_DOMAINS = frozenset({
    # Google, Microsoft, Yahoo, Apple, AOL
    "gmail.com", "googlemail.com", "outlook.com", "outlook.fr", "hotmail.com", "hotmail.fr", "live.com",
    "live.fr", "msn.com", "yahoo.com", "yahoo.fr", "ymail.com", "icloud.com", "me.com", "mac.com", "aol.com",
    # fournisseurs d'accès et messageries françaises
    "orange.fr", "wanadoo.fr", "free.fr", "sfr.fr", "neuf.fr", "laposte.net", "bbox.fr", "numericable.fr",
    # autres messageries courantes
    "proton.me", "protonmail.com", "pm.me", "tutanota.com", "tuta.io", "gmx.com", "gmx.fr", "gmx.de",
    "gmx.net", "web.de", "mail.com", "zoho.com", "yandex.com", "yandex.ru", "mail.ru", "qq.com", "163.com",
})


def is_webmail(domain: str | None) -> bool:
    return (domain or "").lower() in WEBMAIL_DOMAINS

def registrable_domain(host: str) -> str:
    """Regroupe les sous-domaines usuels, y compris les suffixes à deux labels (co.uk…)."""
    try:
        return str(ip_address(host))
    except ValueError:
        parts = host.split(".")
        size = 3 if len(parts) >= 3 and len(parts[-2]) <= 3 and len(parts[-1]) == 2 else 2
        return ".".join(parts[-size:])

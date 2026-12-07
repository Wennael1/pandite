"""Historique des certificats du domaine (crt.sh, Certificate Transparency) : sous-domaines et derniers certificats."""
from __future__ import annotations

import httpx

from app.core.domains import is_webmail
from app.core.models import InputType, Query, Result
from app.core.registry import module
from app.modules.subdomains import CRTSH, CRTSH_TIMEOUT, _cached_json, crtsh_hosts

MAX_SUBDOMAINS = 300
MAX_CERTS = 15


def _issuer_cn(issuer: str | None) -> str | None:
    """« C=US, O=Let's Encrypt, CN=R3 » -> « Let's Encrypt R3 »."""
    if not issuer:
        return None
    parts = dict(p.split("=", 1) for p in issuer.split(", ") if "=" in p)
    return " ".join(x for x in (parts.get("O"), parts.get("CN")) if x) or issuer


def parse(rows: list[dict], domain: str) -> dict:
    subs = {h for h in crtsh_hosts(rows) if h == domain or h.endswith("." + domain)}
    certs = sorted(rows, key=lambda r: r.get("not_before") or "", reverse=True)
    return {
        "domain": domain,
        "total_certs": len(rows),
        "subdomain_count": len(subs),
        "subdomains": sorted(subs)[:MAX_SUBDOMAINS],
        # une ligne lisible par certificat : « 2026-01-13 → 2027-02-14 · www.python.org · GlobalSign … »
        "recent_certs": [
            f"{(c.get('not_before') or '')[:10]} → {(c.get('not_after') or '')[:10]} · "
            f"{c.get('common_name') or '?'} · {_issuer_cn(c.get('issuer_name')) or '?'}"
            for c in certs[:MAX_CERTS]
        ],
    }


@module(name="crtsh", inputs={InputType.EMAIL, InputType.DOMAIN}, timeout=70, description="Certificats du domaine (crt.sh) : sous-domaines")
async def run(query: Query, client: httpx.AsyncClient) -> list[Result]:
    domain = query.domain
    if query.type is InputType.EMAIL and is_webmail(domain):
        return []  # Gmail, Outlook… : décrit le fournisseur, pas la personne
    base = dict(module="crtsh", platform=f"crt.sh {domain}", domain="crt.sh",
                url=f"https://crt.sh/?q=%25.{domain}")
    # même requête (et même cache) que le module subdomains : crt.sh limite les appels simultanés
    rows, error = await _cached_json(client, "crtsh", CRTSH, {"q": f"%.{domain}", "output": "json"}, CRTSH_TIMEOUT,
                                     retry=False)
    if error or not isinstance(rows, list):
        return [Result(**base, exists=None, error=error or "réponse inattendue de crt.sh")]
    return [Result(**base, exists=bool(rows), data=parse(rows, domain))]

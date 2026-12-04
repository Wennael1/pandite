"""Historique des certificats du domaine (crt.sh, Certificate Transparency) : sous-domaines et derniers certificats."""
from __future__ import annotations

import re

import httpx

from app.core.domains import is_webmail
from app.core.models import InputType, Query, Result
from app.core.registry import module

HOST_RE = re.compile(r"^(?:\*\.)?([a-z0-9-]+\.)+[a-z0-9-]+$")
MAX_SUBDOMAINS = 300
MAX_CERTS = 15


def _issuer_cn(issuer: str | None) -> str | None:
    """« C=US, O=Let's Encrypt, CN=R3 » -> « Let's Encrypt R3 »."""
    if not issuer:
        return None
    parts = dict(p.split("=", 1) for p in issuer.split(", ") if "=" in p)
    return " ".join(x for x in (parts.get("O"), parts.get("CN")) if x) or issuer


def parse(rows: list[dict], domain: str) -> dict:
    subs: set[str] = set()
    for row in rows:
        for name in (row.get("name_value") or "").lower().split("\n"):
            name = name.strip()
            # name_value contient aussi des emails (certificats S/MIME) : on ne garde que les hôtes du domaine
            if HOST_RE.match(name):
                name = name.removeprefix("*.")
                if name == domain or name.endswith("." + domain):
                    subs.add(name)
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
    r = await client.get("https://crt.sh/", params={"q": f"%.{domain}", "output": "json"}, timeout=65)
    if r.status_code != 200:
        return [Result(**base, exists=None, error=f"HTTP {r.status_code}")]
    try:
        rows = r.json()
    except ValueError:  # crt.sh renvoie une page HTML quand il est surchargé
        return [Result(**base, exists=None, error="réponse non JSON (crt.sh surchargé ?)")]
    data = parse(rows, domain)
    return [Result(**base, exists=bool(rows), data=data)]

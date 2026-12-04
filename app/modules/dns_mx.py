"""DNS du domaine (de l'email ou saisi directement) : MX, A/AAAA, NS, CNAME, SOA, CAA, SPF, DMARC."""
from __future__ import annotations

import dns.asyncresolver
import dns.exception
import dns.resolver
import httpx

from app.core.domains import is_webmail
from app.core.models import InputType, Query, Result
from app.core.registry import module


async def _lookup(resolver: dns.asyncresolver.Resolver, name: str, rtype: str) -> list[str]:
    """Liste des enregistrements ; vide si absents. NXDOMAIN est propagé."""
    try:
        answer = await resolver.resolve(name, rtype)
    except (dns.resolver.NoAnswer, dns.resolver.NoNameservers, dns.exception.Timeout):
        return []
    if rtype == "MX":
        return [f"{r.preference} {r.exchange.to_text(omit_final_dot=True)}" for r in sorted(answer, key=lambda r: r.preference)]
    if rtype == "TXT":
        return [b"".join(r.strings).decode(errors="replace") for r in answer]
    if rtype in ("NS", "CNAME"):
        return sorted(r.target.to_text(omit_final_dot=True) for r in answer)
    return [r.to_text() for r in answer]


async def _soa(resolver: dns.asyncresolver.Resolver, name: str) -> str | None:
    try:
        r = (await resolver.resolve(name, "SOA"))[0]
    except (dns.resolver.NoAnswer, dns.resolver.NoNameservers, dns.exception.Timeout):
        return None
    rname = r.rname.to_text(omit_final_dot=True)
    # le premier point du RNAME remplace le @ (dns-admin.google.com -> dns-admin@google.com)
    return f"{r.mname.to_text(omit_final_dot=True)} · contact {rname.replace('.', '@', 1)} · série {r.serial}"


@module(name="dns_mx", inputs={InputType.EMAIL, InputType.DOMAIN}, timeout=15, description="DNS du domaine : MX, A, NS, SOA, CAA, SPF, DMARC")
async def run(query: Query, client: httpx.AsyncClient) -> list[Result]:
    domain = query.domain
    if query.type is InputType.EMAIL and is_webmail(domain):
        return []  # Gmail, Outlook… : décrit le fournisseur, pas la personne
    resolver = dns.asyncresolver.Resolver()
    resolver.lifetime = 8
    base = dict(module="dns_mx", platform=f"DNS {domain}", domain=domain)

    try:
        mx = await _lookup(resolver, domain, "MX")
    except dns.resolver.NXDOMAIN:
        return [Result(**base, exists=False, data={"domain": domain, "nxdomain": True})]
    except dns.exception.Timeout:
        return [Result(**base, exists=None, error="timeout DNS")]

    a = await _lookup(resolver, domain, "A")
    aaaa = await _lookup(resolver, domain, "AAAA")
    txt = await _lookup(resolver, domain, "TXT")
    ns = await _lookup(resolver, domain, "NS")
    cname = await _lookup(resolver, domain, "CNAME")
    caa = await _lookup(resolver, domain, "CAA")
    soa = await _soa(resolver, domain)
    try:
        dmarc = [t for t in await _lookup(resolver, f"_dmarc.{domain}", "TXT") if t.lower().startswith("v=dmarc1")]
    except dns.resolver.NXDOMAIN:
        dmarc = []

    data = {
        "domain": domain,
        "mx": mx,
        "a": a,
        "aaaa": aaaa,
        "ns": ns,
        "cname": cname,
        "soa": soa,
        "caa": caa,
        "txt": txt,
        "spf": next((t for t in txt if t.lower().startswith("v=spf1")), None),
        "dmarc": dmarc[0] if dmarc else None,
    }
    # « existe » = pour un email, le domaine peut recevoir du courrier ; pour un domaine, il existe dans le DNS
    exists = bool(mx) if query.type is InputType.EMAIL else True
    return [Result(**base, exists=exists, data=data)]

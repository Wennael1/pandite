"""DNS du domaine (de l'email ou saisi directement) : MX, A/AAAA, NS, CNAME, SOA, CAA, SPF, DMARC.

Chaque type interrogé a un état distinct (data["dns_status"]) :
- « ok » : enregistrements trouvés ;
- « nodata » : le nom existe mais n'a pas d'enregistrement de ce type (réponse NOERROR vide) ;
- « nxdomain » : le nom n'existe pas ;
- « erreur : … » : délai dépassé ou serveurs DNS en échec (SERVFAIL, refus) : on ne sait pas.
Une erreur n'est jamais présentée comme une absence.
"""
from __future__ import annotations

import dns.asyncresolver
import dns.exception
import dns.resolver
import httpx

from app.core.domains import is_webmail
from app.core.models import InputType, Query, Result
from app.core.registry import module

OK, NODATA, NXDOMAIN = "ok", "nodata", "nxdomain"


def error_status(exc: Exception) -> str:
    if isinstance(exc, dns.exception.Timeout):
        return "erreur : délai DNS dépassé"
    if isinstance(exc, dns.resolver.NoNameservers):
        return "erreur : serveurs DNS en échec (SERVFAIL ou refus)"
    return f"erreur : {type(exc).__name__}"


def is_error(status: str) -> bool:
    return status.startswith("erreur")


def _format(answer, rtype: str) -> list[str]:
    if rtype == "MX":
        return [f"{r.preference} {r.exchange.to_text(omit_final_dot=True)}" for r in sorted(answer, key=lambda r: r.preference)]
    if rtype == "TXT":
        return [b"".join(r.strings).decode(errors="replace") for r in answer]
    if rtype in ("NS", "CNAME"):
        return sorted(r.target.to_text(omit_final_dot=True) for r in answer)
    return [r.to_text() for r in answer]


async def _resolve(resolver: dns.asyncresolver.Resolver, name: str, rtype: str):
    """(réponse, état) : la réponse vaut None sauf si l'état est « ok »."""
    try:
        return await resolver.resolve(name, rtype), OK
    except dns.resolver.NXDOMAIN:
        return None, NXDOMAIN
    except dns.resolver.NoAnswer:
        return None, NODATA
    except (dns.resolver.NoNameservers, dns.exception.Timeout) as e:
        return None, error_status(e)


async def lookup(resolver: dns.asyncresolver.Resolver, name: str, rtype: str) -> tuple[list[str], str]:
    """(enregistrements, état) ; l'état vaut ok / nodata / nxdomain / « erreur : … »."""
    answer, status = await _resolve(resolver, name, rtype)
    return (_format(answer, rtype) if answer is not None else []), status


async def _soa(resolver: dns.asyncresolver.Resolver, name: str) -> tuple[str | None, str]:
    answer, status = await _resolve(resolver, name, "SOA")
    if answer is None:
        return None, status
    r = answer[0]
    rname = r.rname.to_text(omit_final_dot=True)
    # le premier point du RNAME remplace le @ (dns-admin.google.com -> dns-admin@google.com)
    return f"{r.mname.to_text(omit_final_dot=True)} · contact {rname.replace('.', '@', 1)} · série {r.serial}", OK


@module(name="dns_mx", inputs={InputType.EMAIL, InputType.DOMAIN}, timeout=15, description="DNS du domaine : MX, A, NS, SOA, CAA, SPF, DMARC")
async def run(query: Query, client: httpx.AsyncClient) -> list[Result]:
    domain = query.domain
    if query.type is InputType.EMAIL and is_webmail(domain):
        return []  # Gmail, Outlook… : décrit le fournisseur, pas la personne
    resolver = dns.asyncresolver.Resolver()
    resolver.lifetime = 8
    base = dict(module="dns_mx", platform=f"DNS {domain}", domain=domain)

    mx, mx_status = await lookup(resolver, domain, "MX")
    if mx_status == NXDOMAIN:
        return [Result(**base, exists=False, data={"domain": domain, "nxdomain": True,
                                                   "dns_status": {"mx": NXDOMAIN}})]
    if is_error(mx_status):
        # SERVFAIL / délai dès la 1re question : le domaine n'est pas déclaré absent
        return [Result(**base, exists=None, data={"domain": domain, "dns_status": {"mx": mx_status}},
                       error=mx_status.removeprefix("erreur : "))]

    status = {"mx": mx_status}
    records: dict[str, list[str]] = {"mx": mx}
    for rtype in ("A", "AAAA", "TXT", "NS", "CNAME", "CAA"):
        records[rtype.lower()], status[rtype.lower()] = await lookup(resolver, domain, rtype)
    soa, status["soa"] = await _soa(resolver, domain)
    dmarc_txt, status["dmarc"] = await lookup(resolver, f"_dmarc.{domain}", "TXT")
    dmarc = [t for t in dmarc_txt if t.lower().startswith("v=dmarc1")]
    if status["dmarc"] == OK and not dmarc:
        status["dmarc"] = NODATA  # TXT présent mais pas de politique DMARC

    txt = records["txt"]
    data = {
        "domain": domain,
        **records,
        "soa": soa,
        "spf": next((t for t in txt if t.lower().startswith("v=spf1")), None),
        "dmarc": dmarc[0] if dmarc else None,
        "dns_status": status,
    }
    errors = sorted(k for k, v in status.items() if is_error(v))
    if errors:
        data["dns_errors"] = errors  # types non vérifiés : leur absence n'est pas prouvée
    # « existe » = pour un email, le domaine peut recevoir du courrier ; pour un domaine, il existe dans le DNS
    exists = bool(mx) if query.type is InputType.EMAIL else True
    return [Result(**base, exists=exists, data=data)]

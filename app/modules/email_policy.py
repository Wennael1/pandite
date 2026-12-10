"""Domaine (saisi ou de l'email) -> politiques de messagerie publiées dans le DNS : MTA-STS, TLS-RPT, BIMI, DKIM.

Uniquement des requêtes DNS (TXT) au résolveur : aucun contact avec les serveurs du domaine
(la politique MTA-STS complète, servie en HTTPS par mta-sts.<domaine>, n'est pas lue).
- _mta-sts.<domaine> : « v=STSv1; id=… » ;
- _smtp._tls.<domaine> : « v=TLSRPTv1; rua=… » (adresse de réception des rapports) ;
- default._bimi.<domaine> : « v=BIMI1; l=<logo SVG>; a=<certificat VMC> » ;
- <sélecteur>._domainkey.<domaine> pour une courte liste de sélecteurs courants : le sélecteur trouvé
  indique souvent le fournisseur de messagerie (google -> Google Workspace, selector1 -> Microsoft 365…).
  Un sélecteur inventé est aussi interrogé : s'il répond, c'est un joker (*._domainkey ; example.com
  répond « v=DKIM1; p= » à tout sélecteur) et la liste n'est pas affichée.
Testé le 2026-12-09 : gmail.com (MTA-STS, TLS-RPT), cnn.com et paypal.com (BIMI), python.org (DKIM google).
"""
from __future__ import annotations

import asyncio
import re

import dns.asyncresolver
import httpx

from app.core.domains import is_webmail
from app.core.models import InputType, Query, Result
from app.core.registry import module
from app.modules.dns_mx import OK, is_error, lookup

# sélecteur -> fournisseur probable (convention de nommage du fournisseur, c'est un indice)
DKIM_SELECTORS = {
    "google": "Google Workspace",
    "selector1": "Microsoft 365",
    "selector2": "Microsoft 365",
    "k1": "Mailchimp / Mandrill",
    "protonmail": "Proton Mail",
    "fm1": "Fastmail",
    "zoho": "Zoho Mail",
    "default": None,
    "dkim": None,
    "mail": None,
    "s1": None,
    "s2": None,
}
# sélecteur inventé : s'il répond, le domaine publie un joker *._domainkey (la liste ne dit alors rien)
CANARY = "pandite-selecteur-invente-7q3x"
BIMI_TAG_RE = re.compile(r"\b([la])=([^;\s]+)")


def first_with(records: list[str], prefix: str) -> str | None:
    return next((t for t in records if t.replace(" ", "").lower().startswith(prefix)), None)


def parse_bimi(record: str) -> dict:
    tags = dict(BIMI_TAG_RE.findall(record))
    return {k: v for k, v in (("logo", tags.get("l")), ("certificat_vmc", tags.get("a"))) if v}


def parse_tlsrpt(record: str) -> list[str]:
    m = re.search(r"rua=([^;]+)", record)
    return [x.strip() for x in m.group(1).split(",")] if m else []


@module(name="email_policy", inputs={InputType.EMAIL, InputType.DOMAIN}, timeout=20,
        description="Politiques de messagerie du domaine (DNS) : MTA-STS, TLS-RPT, BIMI, DKIM")
async def run(query: Query, client: httpx.AsyncClient) -> list[Result]:
    domain = query.domain
    if query.type is InputType.EMAIL and is_webmail(domain):
        return []  # Gmail, Outlook… : décrit le fournisseur, pas la personne
    resolver = dns.asyncresolver.Resolver()
    resolver.lifetime = 8
    base = dict(module="email_policy", platform=f"Messagerie {domain}", domain=domain, category="info")

    names = {"mta_sts": f"_mta-sts.{domain}", "tls_rpt": f"_smtp._tls.{domain}", "bimi": f"default._bimi.{domain}"}
    names.update({f"dkim:{s}": f"{s}._domainkey.{domain}" for s in (*DKIM_SELECTORS, CANARY)})
    answers = dict(zip(names, await asyncio.gather(*(lookup(resolver, n, "TXT") for n in names.values()))))

    status = {k: st for k, (_, st) in answers.items()}
    errors = sorted(k for k, st in status.items() if is_error(st))
    if len(errors) == len(names):
        return [Result(**base, exists=None, error="DNS injoignable (délai ou SERVFAIL sur toutes les questions)")]

    data: dict = {"domain": domain}
    if rec := first_with(answers["mta_sts"][0], "v=stsv1"):
        data["mta_sts"] = rec
    if rec := first_with(answers["tls_rpt"][0], "v=tlsrptv1"):
        data["tls_rpt"] = rec
        if rua := parse_tlsrpt(rec):
            data["tls_rpt_rapports"] = rua
    if rec := first_with(answers["bimi"][0], "v=bimi1"):
        data["bimi"] = rec
        data.update({f"bimi_{k}": v for k, v in parse_bimi(rec).items()})
    dkim, hints = [], set()
    wildcard = answers[f"dkim:{CANARY}"][0]
    if wildcard:  # ex. example.com : « *._domainkey » répond « v=DKIM1; p= » à tout sélecteur
        data["dkim_joker"] = wildcard[0]
    for sel, provider in ({} if wildcard else DKIM_SELECTORS).items():
        records, st = answers[f"dkim:{sel}"]
        rec = first_with(records, "v=dkim1") or next((r for r in records if "p=" in r), None)
        if st == OK and rec:
            revoked = re.search(r"\bp=\s*(;|$)", rec) is not None  # clé vide = sélecteur révoqué
            dkim.append(sel + (f" ({provider})" if provider else "") + (" · clé révoquée" if revoked else ""))
            if provider and not revoked:
                hints.add(provider)
    if dkim:
        data["dkim_selecteurs"] = dkim
    if hints:
        data["fournisseur_probable"] = sorted(hints)
    data["selecteurs_dkim_testes"] = len(DKIM_SELECTORS)
    if errors:
        data["non_verifies"] = errors  # erreur DNS : absence non prouvée
    found = any(k in data for k in ("mta_sts", "tls_rpt", "bimi", "dkim_selecteurs", "dkim_joker"))
    if not found and errors:
        return [Result(**base, exists=None, data=data, error="DNS partiellement injoignable")]
    return [Result(**base, exists=found, data=data)]

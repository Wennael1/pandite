"""RDAP / WHOIS : analyse hors ligne (réponses enregistrées et allégées), parcours simulé, et tests réseau réels."""
import asyncio
from datetime import datetime, timezone

import httpx
import pytest

from app.core import store
from app.core.inputs import parse_input
from app.core.models import InputType
from app.modules import rdap
from app.modules.rdap import (age_fields, iana_refer, parse_date, parse_domain, parse_ip, related_registrar_url,
                              run, server_for_domain, server_for_ip, whois_domain, whois_ip)

NOW = datetime(2026, 12, 1, tzinfo=timezone.utc)

DNS_SERVICES = [
    [["org", "ngo"], ["https://rdap.publicinterestregistry.org/rdap/"]],
    [["com", "net"], ["https://rdap.verisign.com/com/v1/"]],
    [["fr"], ["https://rdap.nic.fr/"]],
    [["uk"], ["http://rdap.nominet.uk/uk/", "https://rdap.nominet.uk/uk/"]],
]
IPV4_SERVICES = [
    [["8.0.0.0/8", "23.0.0.0/8"], ["https://rdap.arin.net/registry/", "http://rdap.arin.net/registry/"]],
    [["193.0.0.0/8"], ["https://rdap.db.ripe.net/"]],
]


def _vc(*props):
    return ["vcard", [["version", {}, "text", "4.0"], *props]]


# python.org allégé : registre PIR (mince) puis registrar Gandi (titulaire masqué, organisation visible)
PIR = {
    "objectClassName": "domain", "ldhName": "python.org", "status": ["client transfer prohibited"],
    "events": [{"eventAction": "registration", "eventDate": "1995-03-27T05:00:00.545Z"},
               {"eventAction": "expiration", "eventDate": "2033-03-28T05:00:00Z"},
               {"eventAction": "last changed", "eventDate": "2026-08-12T05:01:11.536Z"}],
    "nameservers": [{"ldhName": "ns-484.awsdns-60.com"}, {"ldhName": "NS-1134.awsdns-13.org"}],
    "entities": [{"roles": ["registrar"], "vcardArray": _vc(["fn", {}, "text", "Gandi SAS"]),
                  "entities": [{"roles": ["abuse"], "vcardArray": _vc(["email", {}, "text", "abuse@support.gandi.net"])}]}],
    "links": [{"rel": "related", "href": "https://rdap.gandi.net/domain/python.org", "type": "application/rdap+json"},
              {"rel": "self", "href": "https://rdap.publicinterestregistry.org/rdap/domain/python.org"}],
}
GANDI = {
    "objectClassName": "domain", "ldhName": "python.org",
    "events": [{"eventAction": "registration", "eventDate": "1995-03-27T05:00:00Z"}],
    "entities": [
        {"roles": ["registrant"], "remarks": [{"title": "REDACTED FOR PRIVACY"}],
         "vcardArray": _vc(["fn", {}, "text", "Redacted for Privacy"], ["org", {}, "text", "Python Software Foundation"],
                           ["adr", {"cc": "US"}, "text", ["", "", "", "", "Oregon", "", ""]],
                           ["email", {}, "text", "e89d6901ba3e470e8cedc3eaa32a0074-1697561@contact.gandi.net"])},
        {"roles": ["registrar"], "vcardArray": _vc(["fn", {}, "text", "Gandi SAS"])},
    ],
    "redacted": [{"name": {"description": "Registrant Name"}}],
}
# lemonde.fr allégé (AFNIC) : titulaire organisation en clair
AFNIC_LEMONDE = {
    "objectClassName": "domain", "ldhName": "lemonde.fr", "status": ["server delete prohibited"],
    "events": [{"eventAction": "registration", "eventDate": "2005-08-02T14:16:36Z"},
               {"eventAction": "expiration", "eventDate": "2027-06-09T22:08:09Z"}],
    "entities": [
        {"roles": ["registrar", "sponsor"], "vcardArray": _vc(["fn", {}, "text", "NAMESHIELD"],
                                                               ["email", {}, "text", "registrar@nameshield.net"])},
        {"roles": ["registrant"], "remarks": [{"type": "contact type", "description": ["ORGANIZATION"]}],
         "vcardArray": _vc(["fn", {}, "text", "SOCIETE EDITRICE du monde"], ["org", {}, "text", "SOCIETE EDITRICE DU MONDE"],
                           ["adr", {"cc": "FR"}, "text", ["", "", "67-69 avenue", "PARIS", "", "75013", ""]],
                           ["email", {}, "text", "domain_names@lemonde.fr"])},
    ],
}
# 8.8.8.8 allégé (ARIN)
ARIN = {
    "objectClassName": "ip network", "name": "GOGL", "handle": "NET-8-8-8-0-2", "type": "DIRECT ALLOCATION",
    "startAddress": "8.8.8.0", "endAddress": "8.8.8.255", "cidr0_cidrs": [{"v4prefix": "8.8.8.0", "length": 24}],
    "events": [{"eventAction": "registration", "eventDate": "2023-12-28T17:24:33-05:00"}],
    "entities": [{"roles": ["registrant"],
                  "vcardArray": _vc(["fn", {}, "text", "Google LLC"], ["kind", {}, "text", "org"],
                                    ["adr", {"label": "1600 Amphitheatre Parkway\nMountain View\nCA\n94043\nUnited States"},
                                     "text", ["", "", "", "", "", "", ""]]),
                  "entities": [{"roles": ["abuse"], "vcardArray": _vc(["fn", {}, "text", "Abuse"],
                                                                     ["email", {}, "text", "network-abuse@google.com"])}]}],
}

WHOIS_IT = """
*********************************************************************
* Please note that the following result could be a subgroup of      *
*********************************************************************

Domain:             nic.it
Status:             ok
Created:            1997-08-27 00:00:00
Last Update:        2026-01-16 00:46:30
Expire Date:        2026-12-31

Registrant
  Organization:     ccTLD '.it' Registry - IIT/CNR
  Address:          Via Giuseppe Moruzzi 1
                    Pisa

Registrar
  Organization:     ccTLD 'it' Registry
  Name:             REGISTRY-REG

Nameservers
  dns.nic.it
  a.dns.it
"""
WHOIS_EU = """% The WHOIS service offered by EURid
Domain: europa.eu
Script: LATIN

Registrant:
        NOT DISCLOSED!
        Visit www.eurid.eu for the web-based WHOIS.

Registrar:
        Name: ClearMedia NV
        Website: https://www.clearmedia.be

Name servers:
        ns1bru.europa.eu (147.67.250.2)
        ans1.cw.net
"""
WHOIS_GTLD = """Domain Name: EXAMPLE.ORG
Registrar: Example Registrar, Inc.
Creation Date: 2026-11-20T10:00:00Z
Registry Expiry Date: 2027-11-20T10:00:00Z
Updated Date: 2026-11-21T10:00:00Z
Domain Status: clientTransferProhibited https://icann.org/epp#clientTransferProhibited
Registrant Organization: Example Org
Registrant Country: FR
Name Server: NS1.EXAMPLE.ORG
Name Server: NS2.EXAMPLE.ORG
"""
WHOIS_RIPE = """% This is the RIPE Database query service.
inetnum:        193.0.0.0 - 193.0.7.255
netname:        RIPE-NCC
descr:          RIPE Network Coordination Centre
country:        nl
abuse-mailbox:  abuse@ripe.net
"""


# --- fonctions pures ---
def test_parse_date_formats():
    assert parse_date("1995-03-27T05:00:00.545Z") == "1995-03-27"
    assert parse_date("2023-12-28T17:24:33-05:00") == "2023-12-28"
    assert parse_date("02.01.2025") == "2025-01-02"
    assert parse_date("02-Jan-2025") == "2025-01-02"
    assert parse_date("2025/01/02 10:00") == "2025-01-02"
    assert parse_date("n/a") is None and parse_date(None) is None


def test_age_and_young_domain_alert():
    old = age_fields("1995-03-27", NOW)
    assert old["age"] == "31 ans" and "alerte" not in old
    young = age_fields("2026-11-20", NOW)
    assert young["age_jours"] == 11 and "moins de 30 jours" in young["alerte"]
    assert "alerte" not in age_fields("2026-10-01", NOW)
    assert age_fields(None) == {}
    assert age_fields("2027-12-05", NOW) == {}  # date future (mal lue) : pas d'âge négatif


def test_bootstrap_lookup_and_afnic():
    assert server_for_domain(DNS_SERVICES, "python.org") == "https://rdap.publicinterestregistry.org/rdap/"
    assert server_for_domain(DNS_SERVICES, "www.bbc.co.uk") == "https://rdap.nominet.uk/uk/"  # https préféré
    assert server_for_domain(DNS_SERVICES, "lemonde.fr") == "https://rdap.nic.fr/"
    assert server_for_domain([], "mairie.re") == "https://rdap.nic.fr/"  # extension AFNIC, même hors bootstrap
    assert server_for_domain(DNS_SERVICES, "denic.de") is None
    assert server_for_ip(IPV4_SERVICES, "8.8.8.8") == "https://rdap.arin.net/registry/"
    assert server_for_ip(IPV4_SERVICES, "193.0.6.139") == "https://rdap.db.ripe.net/"
    assert server_for_ip(IPV4_SERVICES, "1.1.1.1") is None


def test_related_registrar_link():
    assert related_registrar_url(PIR, "python.org") == "https://rdap.gandi.net/domain/python.org"
    assert related_registrar_url(AFNIC_LEMONDE, "lemonde.fr") is None


def test_parse_domain_two_hops_masked_organisation():
    data, pivots = parse_domain(PIR, GANDI, NOW)
    assert data["registrar"] == "Gandi SAS"
    assert (data["creation"], data["expiration"], data["modification"]) == ("1995-03-27", "2033-03-28", "2026-08-12")
    assert data["ns"] == ["ns-1134.awsdns-13.org", "ns-484.awsdns-60.com"]
    assert data["organisation"] == "Python Software Foundation" and data["owner_kind"] == "organisation"
    assert data["titulaire_masque"] is True and "titulaire" not in data
    assert data["country"] == "US" and data["region"] == "Oregon"
    assert "contact.gandi.net" not in str(data["email_titulaire"])  # relais : jamais affiché ni relancé
    assert data["contact_abuse_registrar"] == "abuse@support.gandi.net"
    assert pivots == []


def test_parse_domain_afnic_organisation_no_pivot():
    data, pivots = parse_domain(AFNIC_LEMONDE, None, NOW)
    assert data["registrar"] == "NAMESHIELD"
    assert data["organisation"] == "SOCIETE EDITRICE DU MONDE" and data["owner_kind"] == "organisation"
    assert "titulaire" not in data  # même nom que l'organisation
    assert data["email_titulaire"] == "domain_names@lemonde.fr"
    assert pivots == []  # une organisation n'est jamais un pivot


def test_parse_domain_person_clear_email_is_only_pivot():
    person = {"ldhName": "exemple-perso.fr", "entities": [
        {"roles": ["registrar"], "vcardArray": _vc(["fn", {}, "text", "Registrar X"],
                                                   ["email", {}, "text", "support@registrar-x.example"])},
        {"roles": ["registrant"], "remarks": [{"type": "contact type", "description": ["PERSON"]}],
         "vcardArray": _vc(["fn", {}, "text", "Jean Exemple"], ["email", {}, "text", "jean.exemple@example.net"])},
        {"roles": ["abuse"], "vcardArray": _vc(["email", {}, "text", "abuse@registrar-x.example"])},
    ]}
    data, pivots = parse_domain(person, None, NOW)
    assert data["owner_kind"] == "personne" and data["titulaire"] == "Jean Exemple"
    assert [(p.type, p.value, p.strong) for p in pivots] == [(InputType.EMAIL, "jean.exemple@example.net", True)]
    # adresse de rôle : affichée, jamais relancée
    person["entities"][1]["vcardArray"] = _vc(["fn", {}, "text", "Jean Exemple"], ["email", {}, "text", "admin@example.net"])
    person["entities"][1]["remarks"] = [{"type": "contact type", "description": ["PERSON"]}]
    assert parse_domain(person, None, NOW)[1] == []


def test_parse_ip_arin():
    d = parse_ip(ARIN)
    assert d["netname"] == "GOGL" and d["bloc"] == ["8.8.8.0/24"]
    assert d["org"] == "Google LLC" and d["country"] == "United States"
    assert d["contact_abuse"] == "network-abuse@google.com"
    # sans cidr0 : bloc calculé depuis la plage
    assert parse_ip({"startAddress": "10.0.0.0", "endAddress": "10.0.1.255"})["bloc"] == ["10.0.0.0/23"]


def test_whois_parsers():
    it = whois_domain(WHOIS_IT, "nic.it", NOW)
    assert it["registrar"] == "ccTLD 'it' Registry" and it["creation"] == "1997-08-27"
    assert it["expiration"] == "2026-12-31" and it["modification"] == "2026-01-16"
    assert it["organisation"].startswith("ccTLD '.it' Registry") and it["owner_kind"] == "organisation"
    assert it["ns"] == ["a.dns.it", "dns.nic.it"] and it["statuts"] == ["ok"]
    eu = whois_domain(WHOIS_EU, "europa.eu", NOW)
    assert eu["registrar"] == "ClearMedia NV" and eu["titulaire_masque"] is True
    assert eu["ns"] == ["ans1.cw.net", "ns1bru.europa.eu"]
    g = whois_domain(WHOIS_GTLD, "example.org", NOW)
    assert g["registrar"] == "Example Registrar, Inc." and g["statuts"] == ["clientTransferProhibited"]
    assert g["organisation"] == "Example Org" and g["country"] == "FR"
    assert g["ns"] == ["ns1.example.org", "ns2.example.org"] and "moins de 30 jours" in g["alerte"]
    assert whois_domain("No match for \"NOPE.ORG\".", "nope.org") is None
    ip = whois_ip(WHOIS_RIPE)
    assert ip == {"netname": "RIPE-NCC", "plage": "193.0.0.0 - 193.0.7.255", "org": "RIPE Network Coordination Centre",
                  "country": "NL", "contact_abuse": "abuse@ripe.net"}
    assert iana_refer("domain: DE\nwhois:        whois.denic.de\n") == "whois.denic.de"
    assert iana_refer("refer:        whois.ripe.net\n") == "whois.ripe.net"


# --- parcours complet simulé (HTTP simulé, WHOIS sur un faux serveur local) ---
@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "pandite.db")


def _transport(routes: dict, seen: list):
    def handler(request: httpx.Request):
        seen.append(str(request.url))
        body = routes.get(str(request.url))
        if body is None:
            return httpx.Response(404, json={"errorCode": 404})
        return httpx.Response(200, json=body)
    return httpx.MockTransport(handler)


def _go(q, routes, seen):
    async def go():
        async with httpx.AsyncClient(transport=_transport(routes, seen)) as c:
            return await run(parse_input(q), c)
    return asyncio.run(go())


async def _public_unless_loopback(host):
    return not host.startswith("127.")


def test_run_domain_two_hops_and_subdomain(db, monkeypatch):
    monkeypatch.setattr(rdap, "_is_public_host", _public_unless_loopback)
    routes = {"https://data.iana.org/rdap/dns.json": {"services": DNS_SERVICES},
              "https://rdap.publicinterestregistry.org/rdap/domain/python.org": PIR,
              "https://rdap.gandi.net/domain/python.org": GANDI}
    seen: list = []
    r = _go("docs.python.org", routes, seen)[0]
    assert r.exists is True and r.category == "info" and r.platform == "RDAP python.org"
    assert r.data["resolved_from"] == "docs.python.org"
    assert r.data["sources"] == ["rdap.publicinterestregistry.org", "rdap.gandi.net"]
    assert r.pivots == []
    # bootstrap en cache 7 jours : pas de second téléchargement
    seen.clear()
    _go("python.org", routes, seen)
    assert not any("data.iana.org" in u for u in seen)


def test_registrar_hop_cannot_redirect_to_local_network(db, monkeypatch):
    """Le 2e saut vient d'une réponse tierce : une redirection vers le réseau local est refusée."""
    monkeypatch.setattr(rdap, "_is_public_host", _public_unless_loopback)
    seen: list = []

    def handler(request: httpx.Request):
        seen.append(str(request.url))
        if request.url.host == "rdap.gandi.net":
            return httpx.Response(302, headers={"location": "http://127.0.0.1/admin"})
        body = {"https://data.iana.org/rdap/dns.json": {"services": DNS_SERVICES},
                "https://rdap.publicinterestregistry.org/rdap/domain/python.org": PIR}.get(str(request.url))
        return httpx.Response(200, json=body) if body else httpx.Response(404, json={})

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            return await run(parse_input("python.org"), c)
    r = asyncio.run(go())[0]
    assert r.exists is True and r.data["sources"] == ["rdap.publicinterestregistry.org"]
    assert not any("127.0.0.1" in u for u in seen)


def test_run_domain_not_registered(db):
    seen: list = []
    r = _go("domaine-libre-xyz.org", {"https://data.iana.org/rdap/dns.json": {"services": DNS_SERVICES}}, seen)[0]
    assert r.exists is False and "aucun enregistrement" in r.data["note"]


def test_run_ip_rdap(db):
    routes = {"https://data.iana.org/rdap/ipv4.json": {"services": IPV4_SERVICES},
              "https://rdap.arin.net/registry/ip/8.8.8.8": ARIN}
    r = _go("8.8.8.8", routes, [])[0]
    assert r.exists is True and r.data["netname"] == "GOGL" and r.pivots == []


def test_run_private_ip_without_network(db):
    r = _go("192.168.1.1", {}, [])[0]
    assert r.exists is False


def test_whois_port43_fallback(db, monkeypatch):
    """Extension sans RDAP (.de) : whois.iana.org donne le serveur, puis WHOIS port 43 (faux serveur local)."""
    answers = {"whois.iana.org": {"de": "domain: DE\nwhois:        whois.denic.de\n"},
               "whois.denic.de": {"example.de": "Domain: example.de\nNserver: a.iana-servers.net\nStatus: connect\n"
                                                "Changed: 2018-03-12T21:44:25+01:00\n"}}
    asked: list = []

    async def serve(host):
        async def handle(reader, writer):
            q = (await reader.readline()).decode().strip()
            asked.append((host, q))
            writer.write(answers[host].get(q, "% no match\n").encode())
            await writer.drain()
            writer.close()
        return await asyncio.start_server(handle, "127.0.0.1", 0)

    real_open = asyncio.open_connection

    async def fake_open(host, port):
        assert port == 43
        server = await serve(host)
        return await real_open("127.0.0.1", server.sockets[0].getsockname()[1])

    monkeypatch.setattr(rdap.asyncio, "open_connection", fake_open)
    r = _go("example.de", {"https://data.iana.org/rdap/dns.json": {"services": DNS_SERVICES}}, [])[0]
    assert r.exists is True and r.platform == "WHOIS example.de"
    assert r.data["ns"] == ["a.iana-servers.net"] and r.data["statuts"] == ["connect"]
    assert r.data["modification"] == "2018-03-12" and r.data["sources"] == ["WHOIS whois.denic.de"]
    assert asked == [("whois.iana.org", "de"), ("whois.denic.de", "example.de")]


def test_whois_unreachable_is_network_unknown(db, monkeypatch):
    async def refuse(host, port):
        raise ConnectionRefusedError("refusé")
    monkeypatch.setattr(rdap.asyncio, "open_connection", refuse)
    r = _go("example.de", {"https://data.iana.org/rdap/dns.json": {"services": DNS_SERVICES}}, [])[0]
    assert r.exists is None and r.status_detail == "network"


# --- réseau réel (cibles publiques d'organisations) ---
def _live(q):
    async def go():
        async with httpx.AsyncClient() as c:
            return (await run(parse_input(q), c))[0]
    return asyncio.run(go())


@pytest.mark.live
def test_live_python_org():
    r = _live("python.org")
    assert r.exists is True and r.data["creation"] == "1995-03-27"
    assert r.data["organisation"] == "Python Software Foundation" and r.pivots == []


@pytest.mark.live
def test_live_lemonde_fr():
    r = _live("lemonde.fr")
    assert r.exists is True and "rdap.nic.fr" in r.data["sources"] and r.data["owner_kind"] == "organisation"


@pytest.mark.live
def test_live_8_8_8_8():
    r = _live("8.8.8.8")
    assert r.exists is True and "8.8.8.0/24" in r.data["bloc"] and r.data["org"] == "Google LLC"


@pytest.mark.live
def test_live_whois_fallback_nic_it():
    r = _live("nic.it")
    assert r.exists is True and r.platform.startswith("WHOIS") and r.data["creation"] == "1997-08-27"

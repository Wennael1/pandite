"""Exposition (Netlas / InternetDB) et historique du site : fonctions pures, sans réseau."""
from app.modules.exposure import merge_ports, netlas_ports, netlas_software, netlas_whois
from app.modules.site_history import decode, foreign_periods, page_title, parse_hostsearch, periods, sample


def test_netlas_ports_prefers_https_and_dedups():
    d = {"ports": [{"port": 443, "prot4": "tcp", "prot7": "http"}, {"port": 443, "prot4": "tcp", "protocol": "https"},
                   {"port": 53, "prot4": "udp", "protocol": "dns_udp"}, {"port": 80, "prot4": "tcp", "prot7": "http"}]}
    assert netlas_ports(d) == ["53/udp dns", "80/tcp http", "443/tcp https"]


def test_merge_ports_adds_shodan_only_ports():
    assert merge_ports(["443/tcp https"], [443, 22]) == ["443/tcp https", "22/tcp"]


def test_software_and_whois_redacted():
    d = {"software": [{"tag": [{"fullname": "nginx", "nginx": {"version": "1.24"}}, {"name": "PHP"}]}],
         "whois": {"registrar": {"name": "Gandi SAS"}, "created_date": "1995-03-27T05:00:00Z",
                   "registrant": {"organization": "REDACTED FOR PRIVACY", "country": "FR"}}}
    assert netlas_software(d) == ["nginx 1.24", "PHP"]
    assert netlas_whois(d) == {"registrar": "Gandi SAS", "created": "1995-03-27", "registrant_country": "FR"}


def test_periods_group_consecutive_titles():
    t = [("2009", "Boulangerie Dupont"), ("2012", "boulangerie dupont"), ("2016", None), ("2020", "Casino 777")]
    assert periods(t) == ["2009 → 2012 : Boulangerie Dupont", "2016 : (sans titre)", "2020 : Casino 777"]


def test_foreign_periods_flags_unrelated_titles_only():
    t = [("2005", "Python Programming Language"), ("2010", "Achat cialis pas cher"), ("2024", "Welcome to Python.org")]
    assert foreign_periods(t, "python.org") == ["2010"]


def test_sample_keeps_first_and_last():
    rows = [(str(1990 + i), "u") for i in range(30)]
    s = sample(rows, 8)
    assert len(s) == 8 and s[0] == rows[0] and s[-1] == rows[-1]


def test_decode_latin1_meta_and_title():
    raw = '<html><head><meta charset="iso-8859-1"><title>Actualités à la Une</title>'.encode("latin-1")
    assert page_title(decode(raw)) == "Actualités à la Une"


def test_hostsearch_parse_and_quota():
    assert parse_hostsearch("a.ex.com,1.2.3.4\nevil.com,5.6.7.8\n", "ex.com") == ["a.ex.com → 1.2.3.4"]
    assert parse_hostsearch("API count exceeded - Increase Quota with Membership", "ex.com") is None

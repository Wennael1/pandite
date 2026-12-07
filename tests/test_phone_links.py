"""Tests hors ligne de phone_links et des numéros d'exemple de phone_info."""
import asyncio

import phonenumbers

from app.core.inputs import parse_input
from app.modules import phone_info, phone_links


def _num(raw, region="FR"):
    return phonenumbers.parse(raw, region)


def test_variants_fr():
    v = phone_links.variants(_num("+33612345678"))
    for f in ("+33 6 12 34 56 78", "06 12 34 56 78", "0612345678", "06.12.34.56.78", "+33612345678", "0033612345678"):
        assert f in v
    assert len(v) == len(set(v))


def test_links_all_unknown():
    res = asyncio.run(phone_links.run(parse_input("+33612345678"), None))
    assert len(res) >= 15
    assert all(r.exists is None and r.category == "link" and r.data["kind"] == "search_link" for r in res)
    urls = {r.platform: r.url for r in res}
    assert urls["WhatsApp"] == "https://wa.me/33612345678"
    assert urls["Telegram"] == "https://t.me/+33612345678"
    assert urls["Signal"] == "https://signal.me/#p/+33612345678"
    assert "0612345678" in urls["PagesJaunes : annuaire inversé"]
    assert "%2B33+6+12+34+56+78" in urls["Google (toutes les écritures)"]


def test_links_foreign_number_no_fr_directory():
    res = asyncio.run(phone_links.run(parse_input("+1 650-253-0000"), None))
    labels = {r.platform for r in res}
    assert "WhatsApp" in labels and "PagesJaunes : annuaire inversé" not in labels and "Leboncoin" not in labels


def test_premium_number_gets_sva_link():
    labels = {lk[1] for lk in phone_links.links(_num("0899123456"))}
    assert any("SurMaFacture" in lb for lb in labels)


def test_example_numbers():
    assert phone_info.example_reason(_num("+33612345678"))  # exemple phonenumbers / formulaires
    assert phone_info.example_reason(_num("0199001234"))  # plage fiction ARCEP
    assert phone_info.example_reason(_num("0465710000"))
    assert "fiction" in phone_info.example_reason(_num("0639981234"))  # hors plan +33, reconnu quand même
    assert phone_info.example_reason(_num("0142764040")) is None
    assert phone_info.example_reason(_num("+16502530000")) is None


def test_phone_info_alert_and_label():
    r = asyncio.run(phone_info.run(parse_input("+33612345678"), None))[0]
    assert r.data["is_example"] is True and "exemple" in r.data["alerte"]
    assert r.data["operateur_origine"] == "SFR" and "avant portabilité" in r.data["note"]
    r = asyncio.run(phone_info.run(parse_input("01 42 76 40 40"), None))[0]
    assert r.data["is_example"] is False and "alerte" not in r.data


def test_national_fr_dom():
    assert phone_info.national_fr(_num("+262262123456")) == "0262123456"
    assert phone_info.national_fr(_num("+508412345")) == "0508412345"
    assert phone_info.national_fr(_num("+16502530000")) is None

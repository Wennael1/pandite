"""Tests hors ligne du module phone_info."""
import asyncio

from app.core.inputs import parse_input
from app.modules.phone_info import run


def _run(raw):
    return asyncio.run(run(parse_input(raw), None))[0]


def test_french_mobile():
    r = _run("+33 6 12 34 56 78")
    assert r.exists is True
    assert r.data["region"] == "FR"
    assert r.data["line_type"] == "mobile"
    assert r.data["timezones"] == ["Europe/Paris"]
    assert r.data["international"] == "+33 6 12 34 56 78"


def test_french_landline_zone():
    r = _run("01 42 76 40 40")  # région FR par défaut
    assert r.data["line_type"] == "fixe"
    assert r.data["zone"]  # ex. « Paris »
    assert r.data["operateur_origine"] is None  # pas d'opérateur pour un fixe


def test_us_number():
    r = _run("+1 650-253-0000")
    assert r.data["region"] == "US"
    assert r.data["zone"]

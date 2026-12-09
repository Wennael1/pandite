"""Entrée « Entreprise / SIREN » : détection, clé de Luhn, exception La Poste, non-régression du téléphone."""
import pytest

from app.core.inputs import company_id, luhn_ok, parse_input
from app.core.models import InputType

# 380129866 : SIREN d'une grande entreprise cotée (registre public) ; 111111118 : SIREN inventé, clé valide,
# absent du registre (vérifié le 2026-12-09)


@pytest.mark.parametrize("raw,value,siren,siret", [
    ("380129866", "380129866", "380129866", None),
    ("380 129 866", "380129866", "380129866", None),
    ("380 129 866", "380129866", "380129866", None),  # espaces insécables (copier-coller)
    ("38012986648625", "38012986648625", "380129866", "38012986648625"),
    ("380 129 866 48625", "38012986648625", "380129866", "38012986648625"),
    ("111111118", "111111118", "111111118", None),
    # La Poste : SIRET d'établissement hors Luhn, somme des chiffres multiple de 5
    ("35600000071120", "35600000071120", "356000000", "35600000071120"),
])
def test_company_detected(raw, value, siren, siret):
    q = parse_input(raw)
    assert (q.type, q.value, q.siren, q.siret) == (InputType.COMPANY, value, siren, siret)


@pytest.mark.parametrize("raw", [
    "380129867",        # clé fausse
    "38012986648626",   # SIRET : clé fausse
    "35600000071121",   # La Poste : ni Luhn ni somme multiple de 5
    "38012986748625",   # SIREN de l'établissement faux
    "3801298664862",    # 13 chiffres
    "38 01 29 86 6",    # groupement de téléphone, pas de SIREN
])
def test_company_id_rejected(raw):
    assert company_id(raw) is None


def test_luhn():
    assert luhn_ok("380129866") and luhn_ok("35600000000048") and not luhn_ok("35600000071120")


# --- non-régression : le téléphone garde la priorité dès qu'il a sa forme habituelle ---

@pytest.mark.parametrize("raw,e164", [
    ("0612345678", "+33612345678"),
    ("06 12 34 56 78", "+33612345678"),
    ("06.12.34.56.78", "+33612345678"),
    ("+33 6 12 34 56 78", "+33612345678"),
    ("+33612345678", "+33612345678"),
    ("6 12 34 56 78", "+33612345678"),      # 9 chiffres groupés par deux : téléphone
    ("612345679", "+33612345679"),          # 9 chiffres collés, clé de Luhn fausse : téléphone
    ("01 23 45 67 89", "+33123456789"),
    ("+44 20 7946 0958", "+442079460958"),
])
def test_phone_not_taken_for_company(raw, e164):
    q = parse_input(raw)
    assert (q.type, q.value) == (InputType.PHONE, e164)


def test_ambiguous_nine_digits_can_be_forced_to_phone():
    # « 612345678 » : clé de Luhn juste, lu comme SIREN ; le type forcé rend le téléphone
    assert parse_input("612345678").type is InputType.COMPANY
    assert parse_input("612345678", forced=InputType.PHONE).value == "+33612345678"


def test_forced_company_name_and_errors():
    q = parse_input("  Société   Fictive  SARL ", forced=InputType.COMPANY)
    assert (q.type, q.value, q.siren) == (InputType.COMPANY, "Société Fictive SARL", None)
    assert parse_input("380 129 866", forced=InputType.COMPANY).siren == "380129866"
    with pytest.raises(ValueError, match="clé de contrôle"):
        parse_input("380129867", forced=InputType.COMPANY)
    with pytest.raises(ValueError):
        parse_input("-", forced=InputType.COMPANY)


def test_name_and_username_untouched():
    assert parse_input("Jean Dupont").type is InputType.NAME
    assert parse_input("123456").type is InputType.USERNAME


def test_detect_endpoint_company():
    from fastapi.testclient import TestClient

    from app.main import app
    with TestClient(app) as c:
        d = c.get("/api/detect", params={"q": "380 129 866"}).json()
        assert (d["type"], d["value"]) == ("company", "380129866")
        assert c.get("/api/detect", params={"q": "06 12 34 56 78"}).json()["type"] == "phone"
        d = c.get("/api/detect", params={"q": "Société Fictive", "type": "company"}).json()
        assert (d["type"], d["value"]) == ("company", "Société Fictive")

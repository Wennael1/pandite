"""Tests du module phone_arcep : hors ligne sur un extrait figé de MAJNUM (copie du 27/11/2026), plus un test live."""
import asyncio
import os
import time

import httpx
import pytest

from app.core.inputs import parse_input
from app.modules import phone_arcep
from app.modules.phone_arcep import Index, describe, line_kind, parse_majnum, parse_operators

MAJNUM = """EZABPQM;Tranche_Debut;Tranche_Fin;Mnémo;Territoire;Date_Attribution
0612;0612000000;0612999999;SFR0;Métropole;08/12/2011
064466;0644660000;0644669999;ONOF;Métropole;29/03/2023
064467;6,44670E+08;6,44679999E+08;ONOF;Métropole;29/03/2023
097201;0972010000;0972019999;MIXW;Métropole;15/01/2026
063997;0639970000;0639979999;TELC;Mayotte;25/06/2015
063999;0639990000;0639999999;FRTE;Mayotte;01/01/2017
050841;0508410000;0508419999;SPMT;"Saint Pierre et Miquelon";22/04/2024
3949;3949;3949;FRTE;National;01/01/2017
"""
IDENT = """IDENTITE_OPERATEUR;CODE_OPERATEUR;SIRET_ACTEUR;RCS_ACTEUR;ADRESSE_COMPLETE_ACTEUR;ATTRIB_RESS_NUM;DATE_DECLARATION_OPERATEUR
"Color telecom";MIXW;"525053617 00045";PARIS;"adresse";1;13/03/2018
"Onoff telecom";ONOF;"799270160 00010";Paris;"adresse";1;24/03/2015
"Société française du radiotéléphone";SFR0;"343059564 00959";Paris;"adresse";1;28/10/2011
"""
INDEX = Index(parse_majnum(MAJNUM), parse_operators(IDENT))


def test_onoff_virtual():
    d = describe(INDEX, "0644660000", "27/11/2026")
    assert d["code"] == "ONOF" and d["virtuel"] is True and d["attribue"] is True
    assert d["operateur_attributaire"] == "Onoff telecom"
    assert "virtuel" in d["type"] and "alerte" in d
    assert "avant portabilité" in d["note"]


def test_sfr_and_mixw():
    assert describe(INDEX, "0612345678", "x")["code"] == "SFR0"
    d = describe(INDEX, "0972010000", "x")
    assert d["code"] == "MIXW" and d["operateur_attributaire"] == "Color telecom"
    assert d["type"].startswith("fixe non géographique") and d["virtuel"] is False


def test_unassigned():
    d = describe(INDEX, "0799999999", "27/11/2026")
    assert d["attribue"] is False
    assert "non attribué selon l'ARCEP au 27/11/2026" in d["alerte"]


def test_fiction_range_gap_and_bounds():
    assert INDEX.lookup("0639981234") is None  # 06 39 98 : plage fictive, entre deux tranches
    assert INDEX.lookup("0639979999").code == "TELC"  # borne haute incluse
    assert INDEX.lookup("0639990000").code == "FRTE"  # borne basse incluse
    assert INDEX.lookup("0000000000") is None


def test_scientific_notation_and_short_numbers():
    t = INDEX.lookup("0644675555")
    assert t is not None and t.code == "ONOF"
    assert INDEX.lookup("3949").code == "FRTE"
    assert INDEX.lookup("0394900000") is None  # même valeur, autre longueur


def test_line_kind():
    assert line_kind("0142764040") == "fixe"
    assert line_kind("0800123456") == "numéro gratuit"
    assert line_kind("0899123456").startswith("service à valeur ajoutée")
    assert line_kind("0712345678") == "mobile"


@pytest.fixture
def arcep_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(phone_arcep, "arcep_dir", tmp_path)
    return tmp_path


def _serve(request):
    body = MAJNUM if request.url.path.endswith("MAJNUM.csv") else IDENT
    return httpx.Response(200, content=body.encode("latin-1"),
                          headers={"Last-Modified": "Fri, 27 Nov 2026 14:21:29 GMT"})


async def _run(raw, handler):
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
        return await phone_arcep.run(parse_input(raw), c)


def test_run_downloads_and_caches(arcep_dir):
    calls = []

    def handler(req):
        calls.append(req.url.path)
        return _serve(req)

    r = asyncio.run(_run("0644660000", handler))[0]
    assert r.category == "info" and r.data["code"] == "ONOF" and r.data["donnees_du"] == "27/11/2026"
    assert (arcep_dir / "MAJNUM.csv").exists() and len(calls) == 2
    r = asyncio.run(_run("0799999999", handler))[0]
    assert r.data["attribue"] is False and len(calls) == 2  # copie sur disque réutilisée


def test_run_stale_copy_kept(arcep_dir):
    asyncio.run(_run("0612345678", _serve))
    old = time.time() - 8 * 24 * 3600
    for f in ("MAJNUM.csv", "identifiants_CE.csv"):
        os.utime(arcep_dir / f, (old, old))
    r = asyncio.run(_run("0612345678", lambda req: httpx.Response(503)))[0]
    assert r.data["code"] == "SFR0" and "donnees_perimees" in r.data


def test_run_unavailable(arcep_dir):
    r = asyncio.run(_run("0612345678", lambda req: httpx.Response(503)))[0]
    assert r.exists is None and r.status_detail == "network"


def test_run_foreign_number_skipped(arcep_dir):
    assert asyncio.run(_run("+1 650-253-0000", _serve)) == []


@pytest.mark.live
def test_live_arcep(arcep_dir):
    async def go(raw):
        async with httpx.AsyncClient() as c:
            return (await phone_arcep.run(parse_input(raw), c))[0]
    r = asyncio.run(go("0644660000"))
    assert r.data["code"] == "ONOF" and r.data["virtuel"] is True
    assert asyncio.run(go("0799999999")).data["attribue"] is False

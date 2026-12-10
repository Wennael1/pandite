"""Module name_hatvp : CSV simulé (noms inventés) + un test réseau sur un nom inventé."""
import asyncio

import httpx
import pytest

from app.core.inputs import parse_input
from app.core.models import InputType
from app.modules import name_hatvp
from app.modules.name_hatvp import extract, parse_csv, run

HEADER = ("civilite;prenom;nom;classement;type_mandat;qualite;type_document;departement;date_publication;"
          "date_depot;nom_fichier;url_dossier;open_data;statut_publication;id_origine;url_photo")
CSV = "\n".join([
    HEADER,
    "M.;Zephyrin;QUIDAM;QUIDAM Zephyrin1;commune;Maire de Trifouillis;di;44;2025-01-10;2024-12-01;"
    "quidam-zephyrin-di1-commune-44.pdf;/pages_nominatives/quidam-zephyrin-1;;Livrée;;",
    "M.;Zephyrin;QUIDAM;QUIDAM Zephyrin1;epci;Vice-Président de la communauté Trifouillis Agglo;dsp;44;;"
    "2025-03-02;;/pages_nominatives/quidam-zephyrin-1;;En cours;;",
    "M.;Zephyrin;QUIDAM;QUIDAM Zephyrin2;depute;Député du Cantal;dia;15;2024-06-01;2024-05-01;"
    "quidam-zephyrin-dia2-depute-15.pdf;/pages_nominatives/quidam-zephyrin-2;;Livrée;;",
    "Mme;Ondine;QUIDAM;QUIDAM Ondine3;region;Conseillère régionale;di;;;;;/pages_nominatives/quidam-ondine-3;;En cours;;",
]) + "\n"


@pytest.fixture(autouse=True)
def fresh_cache(monkeypatch):
    monkeypatch.setattr(name_hatvp, "_cache", {"at": 0.0, "rows": None})
    monkeypatch.setattr(name_hatvp, "_lock", asyncio.Lock())


def _run(handler, raw, forced=None):
    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            return await run(parse_input(raw, forced), c)
    return asyncio.run(go())


def test_parse_csv_keeps_useful_columns():
    rows = parse_csv("﻿" + CSV)
    assert len(rows) == 4 and rows[0]["nom"] == "QUIDAM" and rows[0]["type_document"] == "di"
    assert "url_photo" not in rows[0]
    with pytest.raises(ValueError):
        parse_csv("a;b\n1;2\n")


def test_extract_groups_by_declarant_exact_name_only():
    c = extract("Zephyrin Quidam", parse_csv(CSV), {})
    assert len(c) == 2  # deux déclarants homonymes, Ondine écartée
    first = next(p for p in c if "Maire de Trifouillis" in p["mandats"])
    assert len(first["declarations"]) == 2 and first["departements"] == ["44"]
    assert first["declarations"][0]["depot"] == "2025-03-02"  # plus récent d'abord
    assert first["declarations"][1]["pdf"].endswith("/livraison/dossiers/quidam-zephyrin-di1-commune-44.pdf")
    assert first["declarations"][1]["type"] == "déclaration d'intérêts"


def test_extract_keyword_ranks_first():
    c = extract("Zephyrin Quidam", parse_csv(CSV), {"departement": "15"})
    assert c[0]["mandats"] == ["Député du Cantal"] and "mot-clé" in c[0]["criteria"]
    assert "lieu différent" in c[1]["criteria"]
    c = extract("Zephyrin Quidam", parse_csv(CSV), {"commune": "Trifouillis"})
    assert "Maire de Trifouillis" in c[0]["mandats"] and "mot-clé" in c[0]["criteria"]


def test_run_simulated_and_cached():
    calls = []

    def handler(req):
        calls.append(req.url)
        return httpx.Response(200, content=CSV.encode())

    res = _run(handler, "Zephyrin Quidam, 44")
    assert len(res) == 2 and all(r.exists and r.confirmation == "possible" and r.category == "info" for r in res)
    assert not any(r.pivots for r in res)
    assert res[0].url == "https://www.hatvp.fr/pages_nominatives/quidam-zephyrin-1"
    assert res[0].data["kind"] == "name_candidate" and "url_dossier" not in res[0].data
    _run(handler, "Ondine Quidam")
    assert len(calls) == 1  # fichier gardé en mémoire


def test_run_zero_and_errors():
    res = _run(lambda req: httpx.Response(200, content=CSV.encode()), "Zorbak Quilmendre")
    assert len(res) == 1 and res[0].exists is False
    name_hatvp._cache.update(at=0.0, rows=None)
    res = _run(lambda req: httpx.Response(429), "Zephyrin Quidam")
    assert res[0].exists is None and "429" in res[0].error
    res = _run(lambda req: httpx.Response(200, content=b"<html>maintenance</html>"), "Zephyrin Quidam")
    assert res[0].exists is None and "inattendu" in res[0].error
    assert name_hatvp._cache["rows"] is None  # une erreur n'est pas gardée


def test_run_single_word_is_unknown():
    seen = []
    res = _run(lambda req: seen.append(req) or httpx.Response(200, content=CSV.encode()), "Quidam", InputType.NAME)
    assert res[0].exists is None and "prénom + nom" in res[0].error and not seen


@pytest.mark.live
def test_live_invented_name_zero():
    async def go():
        async with httpx.AsyncClient() as c:
            rows, err = await name_hatvp.load_rows(c)
            return rows, err, await run(parse_input("Zorbak Quilmendre"), c)
    rows, err, res = asyncio.run(go())
    if err:
        pytest.skip(f"HATVP indisponible : {err}")
    assert len(rows) > 1000 and all(r["nom"] for r in rows[:50])
    assert res[0].exists is False

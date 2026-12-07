"""names.py (fonctions pures) et module name_companies (réponses simulées + un test réseau sur un nom inventé)."""
import asyncio

import httpx
import pytest

from app.core import names, store
from app.core.inputs import parse_input
from app.core.names import COMPOSE, EXACT, NON, PARTIEL, classify_keyword, name_match, normalize, score_candidate, split_name
from app.modules import name_companies
from app.modules.name_companies import extract, run


# --- names.py ---
def test_normalize():
    assert normalize("  Jean-Luc ÉLOI ") == "jean luc eloi"
    assert normalize("Jean-Luc", keep_hyphens=True) == "jean-luc"
    assert normalize("D’Artagnan") == "d' artagnan"


def test_split_name_particles():
    assert split_name("Jean Dupont") == [("Jean", "Dupont")]
    assert split_name("Jean Pierre Dupont") == [("Jean Pierre", "Dupont"), ("Jean", "Pierre Dupont")]
    assert split_name("Jean de La Fontaine") == [("Jean", "de La Fontaine")]


def test_name_match_levels():
    assert name_match("Jean Dupont", "JEAN PIERRE MARIE", "DUPONT") == EXACT
    assert name_match("Jean Dupont", "JEAN-LUC", "DUPONT") == COMPOSE  # « Jean » n'est pas « Jean-Luc »
    assert name_match("Jean Dupont", "PIERRE JEAN", "DUPONT") == COMPOSE
    assert name_match("Jean Dupont", "PAUL", "DUPONT") == PARTIEL
    assert name_match("Jean Dupont", "JEAN", "DUPOND") == NON
    assert name_match("Jean Pierre Dupont", "JEAN-PIERRE", "DUPONT") == EXACT
    assert name_match("Jean-Pierre Dupont", "JEAN PIERRE", "DUPONT") == EXACT
    assert name_match("Hélène Lefèvre", "HELENE", "LEFEVRE") == EXACT
    assert name_match("Jean de La Fontaine", "JEAN", "DE LA FONTAINE") == EXACT
    assert name_match("Jean de La Fontaine", "JEAN", "LA FONTAINE") == EXACT
    assert name_match("Jean Fontaine", "JEAN", "DE LA FONTAINE") == EXACT  # particule omise
    assert name_match("Jean Dupont", None, None) == NON


def test_score_candidate():
    assert score_candidate(EXACT) == (3, ["nom exact"])
    s, c = score_candidate(EXACT, keyword_hit=True, sources=2)
    assert s == 8 and "deux sources" in c
    assert score_candidate(EXACT, keyword_hit=False, compose_prenom=True, account_age_days=3)[0] == -2


def test_classify_keyword():
    assert classify_keyword(None)["kind"] is None
    k = classify_keyword("Lyon")
    assert k["kind"] == "ville" and k["commune"] == "Lyon"
    k = classify_keyword("Bouches-du-Rhône")
    assert k["kind"] == "departement" and k["departement"] == "13"
    assert classify_keyword("69")["departement"] == "69"
    assert classify_keyword("2a")["departement"] == "2A"
    k = classify_keyword("20200")
    assert k["kind"] == "code_postal" and k["departement"] == "2B"
    assert classify_keyword("97400")["departement"] == "974"
    k = classify_keyword("Lyon 1985")
    assert k["commune"] == "Lyon" and k["annee"] == 1985
    k = classify_keyword("Acme SARL")
    assert k["kind"] == "entreprise" and k["entreprise"] == "Acme SARL"
    assert classify_keyword("1990")["kind"] == "annee"


# --- name_companies ---
def _company(siren, nom_complet, commune, dept, dirigeants, etat="A"):
    return {"siren": siren, "nom_complet": nom_complet, "etat_administratif": etat,
            "siege": {"libelle_commune": commune, "code_postal": dept + "000", "departement": dept},
            "dirigeants": dirigeants}


def _pp(nom, prenoms, date="1970-05", qualite="Gérant"):
    return {"nom": nom, "prenoms": prenoms, "date_de_naissance": date, "annee_de_naissance": date[:4],
            "qualite": qualite, "type_dirigeant": "personne physique"}


COMPANIES = [
    _company("111111111", "ALPHA", "LYON 3EME", "69", [_pp("QUIDAM", "ZEPHYRIN ARMAND"),
                                                       _pp("AUTRE", "PAUL")]),
    _company("222222222", "BETA", "PARIS", "75", [_pp("QUIDAM", "ZEPHYRIN ARMAND", qualite="Président"),
                                                  {"denomination": "HOLDING X", "type_dirigeant": "personne morale"}],
             etat="C"),
    _company("333333333", "GAMMA", "VILLEURBANNE", "69", [_pp("QUIDAM", "ZEPHYRIN-LUC", "1980-01"),
                                                         _pp("QUIDAM", "ZEPHYRIN", "1990-12")]),
]


def test_extract_groups_and_filters_exact():
    c = extract("Zephyrin Quidam", COMPANIES, classify_keyword(None))
    # Zéphyrin-Luc écarté (prénom composé), la même personne (même mois de naissance) regroupée sur 2 sociétés
    assert len(c) == 2
    assert c[0]["naissance"] == "05/1970" and [e["siren"] for e in c[0]["entreprises"]] == ["111111111", "222222222"]
    assert c[0]["entreprises"][1]["etat"] == "fermée"
    assert c[0]["entreprises"][1]["url"] == "https://annuaire-entreprises.data.gouv.fr/entreprise/222222222"
    assert c[1]["naissance"] == "12/1990"
    assert all(p["score"] == 3 for p in c)


def test_extract_commune_hit_ranks_first():
    kw = {**classify_keyword("Villeurbanne"), "departement": "69"}
    c = extract("Zephyrin Quidam", COMPANIES, kw)
    assert c[0]["naissance"] == "12/1990" and "mot-clé" in c[0]["criteria"]


def test_extract_company_and_year_filters():
    assert [p["naissance"] for p in extract("Zephyrin Quidam", COMPANIES, classify_keyword("1990"))] == ["12/1990"]
    c = extract("Zephyrin Quidam", COMPANIES, {"entreprise": "beta"})
    assert len(c) == 1 and c[0]["entreprises"][0]["nom"] == "BETA"


@pytest.fixture
def tmp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "t.db")


def _run(handler, raw):
    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            return await run(parse_input(raw), c)
    return asyncio.run(go())


def test_run_simulated(tmp_db):
    seen = []

    def handler(req: httpx.Request):
        seen.append(req.url)
        if req.url.host == "geo.api.gouv.fr":
            return httpx.Response(200, json=[{"nom": "Lyon", "code": "69123", "codeDepartement": "69"}])
        return httpx.Response(200, json={"results": COMPANIES, "total_results": 3, "total_pages": 1})

    res = _run(handler, "Zephyrin Quidam, Lyon")
    api = [u for u in seen if u.host == "recherche-entreprises.api.gouv.fr"]
    assert api and api[0].params["departement"] == "69" and api[0].params["nom_personne"] == "Quidam"
    cands = [r for r in res if r.data.get("kind") == "name_candidate"]
    assert len(cands) == 2
    assert all(r.confirmation == "possible" and r.category == "info" and not r.pivots for r in cands)
    assert cands[0].data["commune"] == "LYON 3EME" and "mot-clé" in cands[0].data["criteria"]
    assert "note" not in cands[0].data
    link = res[-1]
    assert link.category == "link" and link.url.startswith("https://www.bodacc.fr/") and "Quidam" in link.url


def test_run_many_homonyms_note(tmp_db):
    many = [_company(str(100000000 + i), f"SOC{i}", "NANTES", "44", [_pp("QUIDAM", "ZEPHYRIN", f"19{50 + i}-01")])
            for i in range(12)]

    def handler(req):
        return httpx.Response(200, json={"results": many, "total_results": 12, "total_pages": 1})

    cands = [r for r in _run(handler, "Zephyrin Quidam") if r.data.get("kind") == "name_candidate"]
    assert len(cands) == 12 and "homonymes nombreux" in cands[0].data["note"]


def test_run_rate_limited(tmp_db):
    res = _run(lambda req: httpx.Response(429), "Zephyrin Quidam")
    assert res[0].exists is None and "429" in res[0].error
    assert res[1].category == "link"


def test_run_zero(tmp_db):
    res = _run(lambda req: httpx.Response(200, json={"results": [], "total_results": 0, "total_pages": 0}),
               "Zorbak Quilmendre")
    assert res[0].exists is False and res[0].data["candidates"] == 0
    assert not [r for r in res if r.data.get("kind") == "name_candidate"]


def test_run_single_word_is_unknown_not_zero(tmp_db):
    """Un seul mot : aucune recherche n'est faite, donc « inconnu » et pas « aucun dirigeant »."""
    from app.core.models import InputType
    seen = []

    async def go():
        transport = httpx.MockTransport(lambda req: seen.append(req.url) or httpx.Response(404))
        async with httpx.AsyncClient(transport=transport) as c:
            return await run(parse_input("Quilmendre", InputType.NAME), c)
    res = asyncio.run(go())
    assert res[0].exists is None and "prénom + nom" in res[0].error
    assert not [u for u in seen if u.host == "recherche-entreprises.api.gouv.fr"]


@pytest.mark.live
def test_live_invented_name_zero(tmp_db):
    async def go():
        async with httpx.AsyncClient() as c:
            return await run(parse_input("Zorbak Quilmendre"), c)
    res = asyncio.run(go())
    if res[0].exists is None:
        pytest.skip(f"API indisponible : {res[0].error}")
    assert not [r for r in res if r.data.get("kind") == "name_candidate"]
    assert res[0].exists is False

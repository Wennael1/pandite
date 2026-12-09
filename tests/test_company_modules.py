"""Modules company_* : réponses simulées (entreprises et personnes inventées), plus un test live par module.

Live : 380129866 = SIREN d'une grande entreprise cotée (registre public) ; 111111118 = SIREN inventé à clé valide,
absent de toutes les sources (vérifié le 2026-12-09).
"""
import asyncio
import json

import httpx
import pytest

from app.core import company
from app.core.inputs import parse_input
from app.core.models import InputType
from app.modules import (company_boamp, company_decp, company_gleif, company_joafe, company_registry,
                         company_ted)

FAKE_SIREN = "111111118"
ASSO_SIREN = "100000009"
FAKE = {
    "siren": FAKE_SIREN, "nom_complet": "SOCIETE FICTIVE QUIDAM", "nom_raison_sociale": "SOCIETE FICTIVE QUIDAM",
    "sigle": "SFQ", "etat_administratif": "A", "date_creation": "2001-02-03", "nature_juridique": "5710",
    "activite_principale": "62.01Z", "categorie_entreprise": "PME", "tranche_effectif_salarie": "11",
    "nombre_etablissements": 3, "nombre_etablissements_ouverts": 2, "tva": ["FR00111111118"],
    "siege": {"adresse": "1 RUE IMAGINAIRE 99999 NULLEPART", "siret": "11111111800019"},
    "dirigeants": [
        {"nom": "QUIDAM", "prenoms": "ZEPHYRIN", "date_de_naissance": "1970-05", "qualite": "Président",
         "type_dirigeant": "personne physique"},
        {"siren": "999999990", "denomination": "AUDIT FICTIF", "qualite": "Commissaire aux comptes titulaire",
         "type_dirigeant": "personne morale"},
    ],
    "matching_etablissements": [{"siret": "11111111800019", "adresse": "1 RUE IMAGINAIRE 99999 NULLEPART",
                                 "est_siege": True, "etat_administratif": "A", "date_creation": "2001-02-03"}],
    "finances": {"2023": {"ca": 1000, "resultat_net": 10}, "2024": {"ca": 2000, "resultat_net": 20}},
    "complements": {"est_association": False, "identifiant_association": None, "est_ess": True},
}
ASSO = {**FAKE, "siren": ASSO_SIREN, "nom_complet": "AMICALE FICTIVE", "nom_raison_sociale": "AMICALE FICTIVE",
        "sigle": None, "nature_juridique": "9220",
        "complements": {"est_association": True, "identifiant_association": "W999999999"}}


CACHE: dict = {}


@pytest.fixture(autouse=True)
def memory_cache(monkeypatch):
    cache = CACHE
    cache.clear()

    async def get(ns, key):
        return cache.get((ns, key))

    async def put(ns, key, value, ttl):
        cache[(ns, key)] = value

    monkeypatch.setattr(company.store, "cache_get", get)
    monkeypatch.setattr(company.store, "cache_set", put)
    return cache


def registry_answer(req: httpx.Request) -> httpx.Response | None:
    if req.url.host != "recherche-entreprises.api.gouv.fr":
        return None
    q = req.url.params.get("q")
    pool = [FAKE, ASSO, {**FAKE, "siren": "222222226", "nom_complet": "SOCIETE FICTIVE QUIDAM BIS",
                         "nom_raison_sociale": "SOCIETE FICTIVE QUIDAM BIS"}]
    hits = [c for c in pool if c["siren"] == q[:9]] if q.isdigit() else pool
    return httpx.Response(200, json={"results": hits, "total_results": len(hits)})


def run_module(mod, raw, handler, forced=None):
    CACHE.clear()  # chaque appel simulé repart sans cache

    def route(req):
        return registry_answer(req) or handler(req)

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(route)) as c:
            return await mod.run(parse_input(raw, forced), c)
    return asyncio.run(go())


def no_call(req):
    raise AssertionError(f"requête inattendue : {req.url}")


# --- résolution commune ---

def test_resolve_name_exact_unique_or_ambiguous():
    async def go(raw):
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: registry_answer(r))) as c:
            return await company.resolve(c, parse_input(raw, InputType.COMPANY))
    t = asyncio.run(go("Société fictive quidam"))  # accents et casse ignorés, nom exact unique (BIS écartée)
    assert t.siren == FAKE_SIREN and not t.ambiguous
    t = asyncio.run(go("fictive"))  # aucune au nom exact : rien n'est deviné
    assert t.siren is None and t.ambiguous


def test_name_ambiguous_asks_for_siren():
    res = run_module(company_gleif, "fictive", no_call, InputType.COMPANY)
    assert res[0].exists is None and res[0].status_detail == "action_required" and "SIREN requis" in res[0].error


# --- registre ---

def test_registry_siren_and_siret():
    res = run_module(company_registry, "111 111 118", no_call)
    assert len(res) == 1 and res[0].exists is True and res[0].category == "info"
    d = res[0].data
    assert d["denomination"] == "SOCIETE FICTIVE QUIDAM" and d["etat"] == "active"
    assert d["forme_juridique"] == "SAS (5710)" and d["effectif"] == "10 à 19"
    assert d["dirigeants"] == ["ZEPHYRIN QUIDAM, né(e) en 05/1970 — Président",
                               "AUDIT FICTIF (SIREN 999999990) — Commissaire aux comptes titulaire"]
    assert d["finances"].startswith("2024 :") and d["qualites"] == ["ESS"]
    assert res[0].url == "https://annuaire-entreprises.data.gouv.fr/entreprise/111111118"
    res = run_module(company_registry, "11111111800019", no_call)
    assert res[0].data["etablissement"]["siege"] is True


def test_registry_absent_and_error():
    res = run_module(company_registry, "380129866", no_call)  # le registre simulé ne la connaît pas
    assert res[0].exists is False
    res = asyncio.run(_run_plain(company_registry, FAKE_SIREN, lambda r: httpx.Response(503)))
    assert res[0].exists is None and "503" in res[0].error


def test_registry_name_candidates():
    res = run_module(company_registry, "fictive", no_call, InputType.COMPANY)
    assert len(res) == 3 and all(r.exists and r.data["_kind"] == "company_candidate" for r in res)
    assert "vérifier le SIREN" in res[0].data["note"]


async def _run_plain(mod, raw, handler):
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
        return await mod.run(parse_input(raw), c)


# --- GLEIF ---

LEI = "9695000000000000FAKE"
GLEIF_RECORD = {"id": LEI, "attributes": {
    "lei": LEI, "entity": {"legalName": {"name": "SOCIETE FICTIVE QUIDAM"}, "registeredAs": "111 111 118",
                           "jurisdiction": "FR", "status": "ACTIVE", "legalForm": {"id": "6CHY"},
                           "legalAddress": {"addressLines": ["1 RUE IMAGINAIRE"], "postalCode": "99999",
                                            "city": "NULLEPART", "country": "FR"}},
    "registration": {"status": "ISSUED", "initialRegistrationDate": "2015-01-01T00:00:00Z"}}}


def test_gleif_found_with_relations():
    seen = []

    def handler(req):
        seen.append(req)
        path = req.url.path
        if path.endswith("/ultimate-parent"):
            return httpx.Response(404, json={"errors": []})
        if path.endswith("/direct-children"):
            return httpx.Response(200, json={"meta": {"pagination": {"total": 7}}, "data": [
                {"id": "X", "attributes": {"entity": {"legalName": {"name": "FILIALE FICTIVE"}}}}]})
        return httpx.Response(200, json={"data": [GLEIF_RECORD]})

    res = run_module(company_gleif, FAKE_SIREN, handler)
    assert res[0].exists is True and res[0].url.endswith(LEI)
    d = res[0].data
    assert d["lei"] == LEI and d["filiales_directes"] == 7 and "societe_mere_ultime" not in d
    assert d["adresse_legale"] == "1 RUE IMAGINAIRE 99999 NULLEPART FR"
    search = seen[0].url.params
    assert search["filter[entity.registeredAs]"] == "111111118,111 111 118"
    assert search["filter[entity.jurisdiction]"] == "FR"


def test_gleif_none_and_error():
    res = run_module(company_gleif, FAKE_SIREN, lambda r: httpx.Response(200, json={"data": []}))
    assert res[0].exists is False
    res = run_module(company_gleif, FAKE_SIREN, lambda r: httpx.Response(429))
    assert res[0].exists is None and "429" in res[0].error


# --- TED ---

def test_ted_found_query_and_summary():
    bodies = []

    def handler(req):
        bodies.append(json.loads(req.content))
        return httpx.Response(200, json={"totalNoticeCount": 3, "notices": [{
            "publication-number": "123456-2026", "publication-date": "2026-01-02+01:00",
            "buyer-name": {"fra": ["VILLE FICTIVE"]}, "title-proc": {"fra": "Fourniture imaginaire"},
            "winner-name": {"fra": ["SOCIETE FICTIVE QUIDAM", "SOCIETE FICTIVE QUIDAM"]},
            "total-value": 12345.6, "total-value-cur": ["EUR"]}]})

    res = run_module(company_ted, FAKE_SIREN, handler)
    assert bodies[0]["query"].startswith("winner-identifier IN (111111118 111111118*)")
    assert res[0].exists is True and res[0].data["avis"] == 3
    assert res[0].url == "https://ted.europa.eu/fr/notice/-/detail/123456-2026"
    line = res[0].data["derniers_avis"][0]
    assert line.startswith("2026-01-02 · VILLE FICTIVE · Fourniture imaginaire · 12 346 EUR")
    assert "attributaire(s) : SOCIETE FICTIVE QUIDAM —" in line


def test_ted_none_and_error():
    res = run_module(company_ted, FAKE_SIREN, lambda r: httpx.Response(200, json={"totalNoticeCount": 0, "notices": []}))
    assert res[0].exists is False
    res = run_module(company_ted, FAKE_SIREN, lambda r: httpx.Response(500))
    assert res[0].exists is None


# --- BOAMP ---

def test_boamp_found_and_none():
    params = []

    def handler(req):
        params.append(req.url.params)
        return httpx.Response(200, json={"total_count": 12, "results": [{
            "idweb": "26-1", "objet": "Prestation imaginaire", "dateparution": "2026-03-04",
            "nomacheteur": "COMMUNE FICTIVE", "titulaire": ["SOCIETE FICTIVE QUIDAM"],
            "nature_libelle": "Résultat de marché", "url_avis": "https://www.boamp.fr/pages/avis/?q=idweb:26-1"}]})

    res = run_module(company_boamp, "11111111800019", handler)
    assert params[0]["where"] == '"111111118" or "11111111800019"'
    assert res[0].exists is True and res[0].data["avis"] == 12
    assert res[0].data["derniers_avis"][0].endswith("— https://www.boamp.fr/pages/avis/?q=idweb:26-1")
    res = run_module(company_boamp, FAKE_SIREN, lambda r: httpx.Response(200, json={"total_count": 0, "results": []}))
    assert res[0].exists is False


# --- DECP ---

def test_decp_where_clause_covers_all_siret():
    w = company_decp.where_clause("012345674")  # zéro initial : perdu dans un champ entier
    assert "titulaire_id_1>=1234567400000 and titulaire_id_1<=1234567499999" in w
    assert 'startswith(titulaire_id_2,"012345674")' in w and "titulaire_id_3=12345674" in w


def test_decp_found_none_error():
    def handler(req):
        if "min(datenotification)" in req.url.params.get("select", ""):
            return httpx.Response(200, json={"results": [{"debut": "2015-01-01T00:00:00+00:00",
                                                          "fin": "2023-06-30T00:00:00+00:00"}]})
        return httpx.Response(200, json={"total_count": 4, "results": [{
            "id": "X1", "objet": "Travaux imaginaires", "montant": 50000.0, "datenotification": "2023-06-30",
            "acheteur_nom": None, "acheteur_id": "99999999900000", "procedure": "Procédure adaptée"}]})

    res = run_module(company_decp, FAKE_SIREN, handler)
    d = res[0].data
    assert res[0].exists is True and d["marches"] == 4 and d["periode"] == "2015-01-01 → 2023-06-30"
    assert d["derniers_marches"][0] == ("2023-06-30 · acheteur 99999999900000 · Travaux imaginaires · "
                                        "Procédure adaptée · 50 000 € (montant déclaré)")
    res = run_module(company_decp, FAKE_SIREN, lambda r: httpx.Response(200, json={"total_count": 0, "results": []}))
    assert res[0].exists is False
    res = run_module(company_decp, FAKE_SIREN, lambda r: httpx.Response(400, json={"error_code": "ODSQLError"}))
    assert res[0].exists is None and "400" in res[0].error


# --- JOAFE ---

def test_joafe_association_by_rna_and_siren():
    params = []

    def handler(req):
        params.append(req.url.params)
        return httpx.Response(200, json={"total_count": 2, "results": [
            {"dateparution": "2025-11-01", "annonce_type_facette": "Associations loi du 1er juillet 1901/Compte/Initial",
             "titre": "AMICALE FICTIVE", "departement_libelle": "Nullepart", "dca_datecloture": "2025-06-30T12:00:00+00:00",
             "siteweb": "https://amicale.example"},
            {"dateparution": "2010-01-01", "annonce_type_facette": "Associations loi du 1er juillet 1901/Création/Initial",
             "titre": "AMICALE FICTIVE", "objet": "réunir des personnes imaginaires"}]})

    res = run_module(company_joafe, ASSO_SIREN, handler)
    assert params[0]["where"] == 'dca_siren="100000009" or numero_rna="W999999999"'
    d = res[0].data
    assert res[0].exists is True and d["rna"] == "W999999999" and d["annonces"] == 2
    assert d["dernieres_annonces"][0] == "2025-11-01 · Compte · AMICALE FICTIVE · Nullepart · exercice clos le 2025-06-30"
    assert "Création" in d["dernieres_annonces"][1] and d["sites_declares"] == ["https://amicale.example"]


def test_joafe_placeholder_rna_ignored_and_not_association():
    assert company_joafe.rna_of({"complements": {"identifiant_association": "W000000000"}}) is None
    params = []

    def handler(req):
        params.append(req.url.params)
        return httpx.Response(200, json={"total_count": 0, "results": []})

    res = run_module(company_joafe, FAKE_SIREN, handler)
    assert params[0]["where"] == 'dca_siren="111111118"'
    assert res[0].exists is False and "pas une association" in res[0].data["note"]


def test_modules_registered_for_company_only():
    from app.core.registry import discover
    specs = discover()
    for name in ("company_registry", "company_gleif", "company_ted", "company_boamp", "company_decp", "company_joafe"):
        assert specs[name].inputs == {InputType.COMPANY}


# --- live : une vraie requête par module (grande entreprise cotée + SIREN inventé) ---

REAL = "380129866"


def _live(mod, raw):
    async def go():
        async with httpx.AsyncClient() as c:
            return await mod.run(parse_input(raw), c)
    res = asyncio.run(go())
    if res[0].exists is None:
        pytest.skip(f"{mod.NAME} indisponible : {res[0].error}")
    return res


@pytest.mark.live
@pytest.mark.parametrize("mod", [company_registry, company_gleif, company_ted, company_boamp, company_decp])
def test_live_real_and_invented(mod):
    real = _live(mod, REAL)
    assert real[0].exists is True
    fake = _live(mod, FAKE_SIREN)
    assert fake[0].exists is False


@pytest.mark.live
def test_live_joafe():
    assert _live(company_joafe, REAL)[0].data["note"].startswith("pas une association")
    assert _live(company_joafe, FAKE_SIREN)[0].exists is False

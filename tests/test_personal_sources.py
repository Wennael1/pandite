"""Contrats INSEE, OPS et OpenSky rejoués avec des valeurs fictives."""
import asyncio
import base64
import io
import zipfile
from urllib.parse import parse_qs

import httpx
import pytest

from app.core import sessions, store
from app.core.inputs import parse_input
from app.core.models import InputType
from app.modules import company_sirene, epo_ops, opensky_flights, opensky_metadata


@pytest.fixture
def session(tmp_path, monkeypatch):
    monkeypatch.setattr(sessions, "DATA_DIR", tmp_path)
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "pandite.db")
    store.init()
    session = sessions.Session(sessions.new_sid())
    token = sessions.set_current(session)
    yield session
    sessions._current.reset(token)


def offline(handler, scenario):
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await scenario(client)

    return asyncio.run(run())


@pytest.mark.parametrize(("raw", "kind", "value"), [
    ("F-ZQQQ", InputType.AIRCRAFT, "F-ZQQQ"),
    ("N987ZX", InputType.AIRCRAFT, "N987ZX"),
    ("0x00FFAA", InputType.AIRCRAFT, "00ffaa"),
    ("00ffaa", InputType.USERNAME, "00ffaa"),
    ("n987zx", InputType.USERNAME, "n987zx"),
    ("@N987ZX", InputType.USERNAME, "N987ZX"),
    ("N98765ZX", InputType.USERNAME, "N98765ZX"),
    ("000000000", InputType.COMPANY, "000000000"),
])
def test_aircraft_detection(raw, kind, value):
    query = parse_input(raw)
    assert (query.type, query.value) == (kind, value)


def test_force_aircraft():
    assert parse_input("ABCDEF", InputType.AIRCRAFT).value == "abcdef"
    assert parse_input("g-zzxy", InputType.AIRCRAFT).value == "G-ZZXY"
    with pytest.raises(ValueError):
        parse_input("000000000", InputType.AIRCRAFT)


def unexpected(request):
    pytest.fail(f"appel réseau inattendu : {request.url}")


@pytest.mark.parametrize(("source", "query"), [
    (company_sirene, parse_input("Fictivonix SARL", InputType.COMPANY)),
    (epo_ops, parse_input("Fictariel Vexolune")),
    (opensky_flights, parse_input("F-ZQQQ")),
])
def test_missing_key(session, source, query):
    async def scenario(client):
        return await source.run(query, client)

    result, = offline(unexpected, scenario)
    assert (result.url, result.category, result.status_detail) == (
        f"/comptes#{source.MODULE}", "info", "action_required")
    assert result.data["_action_message"] == "clé requise"


def test_sirene_periods_links_and_cache(session):
    session.set_key(company_sirene.MODULE, "fictive-insee")
    seen = []

    def respond(request):
        assert request.headers["X-INSEE-Api-Key-Integration"] == "fictive-insee"
        seen.append(request.url.path)
        if request.url.path.endswith("/siren/000000000"):
            return httpx.Response(200, json={"uniteLegale": {
                "siren": "000000000", "periodesUniteLegale": [
                    {"dateDebut": "2023-01-01", "dateFin": None, "denominationUniteLegale": "Fictivonix",
                     "nomUniteLegale": "NOM À IGNORER", "activitePrincipaleUniteLegale": "62.01Z",
                     "etatAdministratifUniteLegale": "A"},
                    {"dateDebut": "2020-01-01", "dateFin": "2022-12-31",
                     "denominationUniteLegale": "Blorvex", "etatAdministratifUniteLegale": "C"},
                ],
            }})
        p, s = company_sirene.PREDECESSOR, company_sirene.SUCCESSOR
        assert request.url.path.endswith("/siret/liensSuccession")
        assert request.url.params["q"] == f"{p}:000000000* OR {s}:000000000*"
        return httpx.Response(200, json={"header": {"total": 21}, "liensSuccession": [
            {p: "00000000000001", s: "00000000100002", "dateLienSuccession": "2023-01-01"},
            {p: "00000000200003", s: "00000000000004", "transfertSiege": False},
        ]})

    async def scenario(client):
        query = parse_input("000000000")
        periods, links = await company_sirene.run(query, client)
        assert [periods, links] == await company_sirene.run(query, client)
        assert periods.status_detail == links.status_detail == "info"
        assert [p["état"] for p in periods.data["périodes"]] == ["active", "cessée"]
        assert "NOM À IGNORER" not in str(periods.data)
        assert len(links.data["liens de succession"]) == 2 and links.data["extrait"]

    offline(respond, scenario)
    assert len(seen) == 2


OPS_XML = b"""<ops:world-patent-data xmlns:ops="http://ops.epo.org" xmlns="http://www.epo.org/exchange">
  <ops:biblio-search total-result-count="31"><ops:search-result><exchange-documents>
    <exchange-document country="EP" doc-number="0000000" kind="A1">
      <bibliographic-data>
        <publication-reference><document-id><date>20230101</date></document-id></publication-reference>
        <parties>
          <applicants><applicant><applicant-name><name>FICTIVONIX SARL [FR]</name></applicant-name></applicant></applicants>
          <inventors><inventor><inventor-name><name>VEXOLUNE FICTARIEL [FR]</name></inventor-name></inventor></inventors>
        </parties>
        <invention-title lang="en">Fictional invention</invention-title>
      </bibliographic-data>
    </exchange-document>
  </exchange-documents></ops:search-result></ops:biblio-search>
</ops:world-patent-data>"""


@pytest.mark.parametrize(("query", "term", "role"), [
    (parse_input("Fictariel Vexolune, Ville imaginaire"), "Fictariel Vexolune", "inventeurs"),
    (parse_input("Fictivonix SARL", InputType.COMPANY), "Fictivonix SARL", "demandeurs"),
    (parse_input("Fictariel Nomdifférent"), "Fictariel Nomdifférent", None),
])
def test_ops_biblio_and_cache(session, query, term, role):
    session.set_key(epo_ops.MODULE, "client-fictif:secret-fictif")
    seen = []

    def respond(request):
        seen.append(request.url.path)
        if str(request.url) == epo_ops.TOKEN:
            assert request.headers["Authorization"] == "Basic " + base64.b64encode(
                b"client-fictif:secret-fictif").decode()
            assert request.content == b"grant_type=client_credentials"
            return httpx.Response(200, json={"access_token": "jeton-fictif", "expires_in": "1199"})
        assert request.url.path.endswith("/published-data/search/biblio")
        assert request.url.params["q"] == f'ia all "{term}"'
        assert request.headers["Authorization"] == "Bearer jeton-fictif"
        return httpx.Response(200, content=OPS_XML)

    async def scenario(client):
        result, = await epo_ops.run(query, client)
        assert [result] == await epo_ops.run(query, client)
        assert result.status_detail == "info" and result.data["extrait"]
        candidates = result.data["candidats à vérifier (homonymes possibles)"]
        if role:
            assert role in candidates[0]
            assert candidates[0]["publication"] == "EP0000000A1"
        else:
            assert candidates == []

    offline(respond, scenario)
    assert len(seen) == 2


@pytest.fixture
def aircraft_zip(monkeypatch):
    monkeypatch.setattr(opensky_metadata, "_snapshot", None)
    monkeypatch.setattr(opensky_metadata, "_refresh", asyncio.Lock())
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        archive.writestr("snapshot/aircraftDatabase.csv",
                         "icao24,registration,manufacturername,model,typecode,owner\n"
                         "00ffaa,F-ZQQQ,Fictivonix,Aéro fictif,FIC,Nom à ignorer\n")
    return out.getvalue()


def test_aircraft_metadata(aircraft_zip):
    seen = []

    def respond(request):
        seen.append(str(request.url))
        assert not request.headers.get("Authorization")
        return httpx.Response(200, content=aircraft_zip)

    async def scenario(client):
        (a,), (b,) = await asyncio.gather(opensky_metadata.run(parse_input("F-ZQQQ"), client),
                                         opensky_metadata.run(parse_input("0x00ffaa"), client))
        assert a == b and a.status_detail == "info"
        assert a.data["aéronefs"][0]["icao24"] == "00ffaa"
        assert "Nom à ignorer" not in str(a.data)

    offline(respond, scenario)
    assert seen == [opensky_metadata.ARCHIVE]


def test_flights_require_operator_activation(session, monkeypatch):
    session.set_key(opensky_flights.MODULE, "client-fictif:secret-fictif")
    monkeypatch.delenv("PANDITE_OPENSKY_LICENSED", raising=False)

    async def scenario(client):
        return await opensky_flights.run(parse_input("F-ZQQQ"), client)

    result, = offline(unexpected, scenario)
    assert result.status_detail == "action_required" and "accord écrit" in result.error


def test_flights_oauth_resolution_and_cache(session, aircraft_zip, monkeypatch):
    monkeypatch.setenv("PANDITE_OPENSKY_LICENSED", "1")
    session.set_key(opensky_flights.MODULE, "client-fictif:secret-fictif")
    seen = []

    def respond(request):
        path = str(request.url.copy_with(query=None))
        seen.append(path)
        if path == opensky_metadata.ARCHIVE:
            return httpx.Response(200, content=aircraft_zip)
        if path == opensky_flights.TOKEN:
            assert parse_qs(request.content.decode()) == {
                "grant_type": ["client_credentials"], "client_id": ["client-fictif"], "client_secret": ["secret-fictif"]}
            return httpx.Response(200, json={"access_token": "jeton-fictif"})
        assert path == opensky_flights.API
        assert request.headers["Authorization"] == "Bearer jeton-fictif"
        params = request.url.params
        begin, end = int(params["begin"]), int(params["end"])
        assert params["icao24"] == "00ffaa" and end - begin == 2 * 86400 - 1
        return httpx.Response(200, json=[{
            "icao24": "00ffaa", "firstSeen": begin + 30, "lastSeen": begin + 60,
            "estDepartureAirport": None, "estArrivalAirport": None, "callsign": " FIC123 ",
        }])

    async def scenario(client):
        result, = await opensky_flights.run(parse_input("F-ZQQQ"), client)
        assert [result] == await opensky_flights.run(parse_input("0x00ffaa"), client)
        assert result.status_detail == "info"
        assert result.data["vols"][0]["indicatif"] == "FIC123"

    offline(respond, scenario)
    assert seen == [opensky_metadata.ARCHIVE, opensky_flights.TOKEN, opensky_flights.API]

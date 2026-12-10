"""Gestion des fiches fictives par session, hors ligne."""
from datetime import date, datetime, time, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.core import store

from app.core import persona_gen

FIXED = date(2026, 6, 15)


def persona_body(country="FR", **extra):
    return {"profile": persona_gen.generate(country, today=FIXED), **extra}


@pytest.fixture
def browsers(tmp_path, monkeypatch):
    from app.main import app

    monkeypatch.setattr("app.core.sessions.DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "pandite.db")
    monkeypatch.setattr("app.main.modules_for", lambda *args: [])
    with TestClient(app) as owner, TestClient(app) as other:
        yield owner, other


def test_personas_terms_and_navigation(browsers):
    owner, _ = browsers
    for page in ("/", "/outils", "/image", "/comptes", "/mentions-legales"):
        assert "/static/shell.js" in owner.get(page).text  # le menu commun est injecté par shell.js
    assert '"/personas"' in owner.get("/static/shell.js").text
    page = owner.get("/personas")
    assert page.status_code == 200 and 'src="/static/auth.js"' in page.text and "Guide OPSEC" in page.text
    for method, path, body in (
        ("GET", "", None), ("POST", "", persona_body()), ("POST", "/generate", {}), ("GET", "/1", None),
        ("PUT", "/1", persona_body()), ("POST", "/1/journal", {"action": "Exercice"}), ("DELETE", "/1", None),
    ):
        assert owner.request(method, f"/api/personas{path}", json=body).status_code == 403


def test_persona_site_catalog_and_search_controls(browsers):
    owner, _ = browsers
    home = owner.get("/").text
    search_bar = home.split('<div class="search-box">', 1)[1].split('<div class="search-opts">', 1)[0]
    controls = ('id="input-type"', 'id="detected"', 'id="q"', 'id="mode"', 'id="go"')
    positions = [search_bar.index(control) for control in controls]
    assert positions == sorted(positions)
    for value in ("email", "username", "phone", "domain", "ip", "name", "company", "image"):
        assert f'<option value="{value}">' in search_bar
    for value in ("simple", "advanced"):
        assert f'type="radio" name="mode" value="{value}"' in search_bar

    page = owner.get("/personas").text
    assert 'id="persona-sites-template"' in page and "Créer les comptes du persona" in page
    catalog = owner.get("/static/persona_sites.json").json()
    assert [group["group"] for group in catalog] == [
        "Messagerie", "Réseaux", "Messageries instantanées", "Autres utiles en OSINT",
    ]
    sites = [site for group in catalog for site in group["sites"]]
    assert len({site["name"] for site in sites}) == len(sites) == 21
    assert all(site["url"].startswith("https://") and site["requirements"] and site["opsec"] for site in sites)


@pytest.mark.parametrize("country", sorted(persona_gen.COUNTRIES))
def test_generated_identity_is_coherent(country):
    c = persona_gen.COUNTRIES[country]
    p = persona_gen.generate(country, today=FIXED)
    assert (p["city"], p["timezone"]) in c["cities"] and p["language"] == c["lang"]
    assert p["first_name"] in c[p["gender"]]
    # nom de famille inventé : jamais un des vrais noms courants embarqués, et prononçable
    real = {persona_gen._ascii(n) for cc in persona_gen.COUNTRIES.values() for n in cc["last"]}
    for _ in range(50):
        last = persona_gen.invented_surname(c["lang"])
        assert persona_gen._ascii(last) not in real and 4 <= len(last) <= 12 and last[0].isupper()
    born = date.fromisoformat(p["birth_date"])
    assert 24 <= p["age"] <= 52 and FIXED.year - born.year - ((FIXED.month, FIXED.day) < (born.month, born.day)) == p["age"]
    assert str(born.year) in p["background"] and p["city"] in p["bio"]
    assert len(p["interests"]) == 3 and len(p["usernames"]) >= 4
    assert all(addr.split("@")[1] in c["mail"] for addr in p["email_suggestions"])
    assert len(p["password"]) == 20 and not p["password"].isalnum()
    # jamais de champ interdit : visage, téléphone, numéros officiels, adresse postale
    forbidden = {"photo", "avatar", "face", "phone", "telephone", "ssn", "iban", "card", "id_number", "address"}
    assert not forbidden & set(p)


def test_regenerate_keeps_chosen_fields():
    first = persona_gen.generate("US", today=FIXED)
    keep = {k: first[k] for k in ("gender", "first_name", "last_name", "birth_date")}
    again = persona_gen.generate("US", keep, today=FIXED)
    assert {k: again[k] for k in keep} == keep and again["age"] == first["age"]
    with pytest.raises(ValueError):
        persona_gen.generate("XX")


def test_crud_multi_investigations_and_journal(browsers):
    owner, _ = browsers
    owner.post("/api/terms")
    assert owner.post("/api/personas/generate", json={"country": "XX"}).status_code == 422
    generated = owner.post("/api/personas/generate", json={"country": "DE"}).json()
    assert generated["country"] == "DE" and generated["timezone"] == "Europe/Berlin"
    # champs interdits refusés, au niveau de la fiche comme de l'identité
    for prohibited in ("photo", "phone", "iban", "id_number"):
        assert owner.post("/api/personas", json={**persona_body(), prohibited: "x"}).status_code == 422
        bad = persona_body()
        bad["profile"][prohibited] = "x"
        assert owner.post("/api/personas", json=bad).status_code == 422
    assert owner.get("/api/personas").json() == []

    response = owner.post("/api/personas", json=persona_body())
    assert response.status_code == 201
    persona = response.json()
    assert persona["version"] == 2 and persona["status"] == "actif" and persona["investigations"] == []
    url = f"/api/personas/{persona['id']}"
    assert owner.get(url).json() == persona

    yesterday = (datetime.now(timezone.utc).date() - timedelta(days=1)).isoformat()
    update = {**persona_body(), "profile": persona["profile"], "email_created": "persona@example.invalid",
              "investigations": ["ENQ-A", "ENQ-B"], "checklist": {"vm": True, "mailbox": True},
              "accounts": [
                  {"platform": "Exemple", "handle": "persona_ex", "created": "2026-01-02", "state": "actif"},
                  {"platform": "Exemple 2", "url": "https://example.invalid/inscription", "state": "à créer"},
              ],
              "notes": "Notes fictives", "review_date": yesterday, "status": "en pause"}
    assert owner.put(url, json={**update, "checklist": {"inconnu": True}}).status_code == 422
    invalid_account = {"platform": "Exemple", "url": "javascript:alert(1)"}
    assert owner.put(url, json={**update, "accounts": [invalid_account]}).status_code == 422
    updated = owner.put(url, json=update).json()
    assert updated["investigations"] == ["ENQ-A", "ENQ-B"] and updated["review_due"] is True
    assert updated["accounts"][0]["state"] == "actif" and updated["checklist"] == {"vm": True, "mailbox": True}
    assert updated["accounts"][0]["url"] == ""
    assert owner.get(url).json()["accounts"][1] == {
        "platform": "Exemple 2", "url": "https://example.invalid/inscription",
        "state": "à créer", "handle": "", "created": None,
    }
    assert updated["email_created"] == "persona@example.invalid" and updated["status"] == "en pause"
    assert owner.post(f"{url}/journal", json={"action": "Contrôle d’exposition : le pseudo"}).status_code == 201
    journal = owner.get(url).json()["journal"]
    assert [e["action"] for e in journal] == ["Persona créé", "Fiche modifiée", "Contrôle d’exposition : le pseudo"]
    assert all(datetime.fromisoformat(e["at"]).utcoffset() == timedelta(0) for e in journal)

    # contrôle d'exposition : la recherche Pandite accepte le pseudo et l'adresse du persona
    for query, kind in ((persona["profile"]["usernames"][0], "username"), ("persona@example.invalid", "email")):
        response = owner.post("/api/search", json={"query": query, "type": kind})
        assert response.status_code == 200 and response.json()["query"]["value"] == query
    assert owner.delete(url).status_code == 204
    assert owner.get(url).status_code == 404


def test_personas_isolation_and_erase_me(browsers):
    owner, other = browsers
    owner.post("/api/terms")
    other.post("/api/terms")
    persona = owner.post("/api/personas", json=persona_body()).json()
    url = f"/api/personas/{persona['id']}"
    sid = owner.cookies.get("pandite_sid")
    assert other.get("/api/personas").json() == []
    assert other.get(url).status_code == 404
    assert other.put(url, json=persona_body()).status_code == 404
    assert other.post(f"{url}/journal", json={"action": "Tentative"}).status_code == 404
    assert other.delete(url).status_code == 404
    assert owner.get(url).json() == persona

    other_persona = other.post("/api/personas", json=persona_body()).json()
    assert owner.delete("/api/me").status_code == 204
    with store._connect() as con:
        assert con.execute("SELECT id FROM personas WHERE sid=?", (sid,)).fetchall() == []
    owner.post("/api/terms")
    assert owner.get("/api/personas").json() == []
    assert other.get("/api/personas").json() == [other_persona]


def test_v1_persona_still_readable_and_v2_not_purged(browsers, monkeypatch):
    owner, _ = browsers
    monkeypatch.setattr(store, "HISTORY_DAYS", 7)
    owner.post("/api/terms")
    sid = owner.cookies.get("pandite_sid")
    with store._connect() as con:  # fiche créée par la v1
        con.execute("""INSERT INTO personas (sid, profile_json, objective, investigation, end_date, journal_json)
                       VALUES (?, '{"name": "FICTIF x"}', 'Objectif v1', 'TP-1', '2026-03-01', '[]')""", (sid,))
    v1 = owner.get("/api/personas").json()[0]
    assert v1["version"] == 1 and v1["notes"] == "Objectif v1" and v1["investigations"] == ["TP-1"]
    v2 = owner.post("/api/personas", json=persona_body()).json()

    store.purge(now=datetime.combine(date(2030, 1, 1), time.min, timezone.utc).timestamp())
    # la fiche v1 suit encore sa date de fin ; un persona v2 n'expire pas (réutilisable)
    assert [p["id"] for p in owner.get("/api/personas").json()] == [v2["id"]]

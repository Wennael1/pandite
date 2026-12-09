"""Gestion des fiches fictives par session, hors ligne."""
from datetime import date, datetime, time, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.core import store

TRACKING = {"objective": "Exercice fictif", "investigation": "TP-EXEMPLE", "end_date": "2099-01-02"}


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
        ("GET", "", None), ("POST", "", TRACKING), ("GET", "/1", None),
        ("PUT", "/1", TRACKING), ("POST", "/1/journal", {"action": "Exercice fictif"}), ("DELETE", "/1", None),
    ):
        assert owner.request(method, f"/api/personas{path}", json=body).status_code == 403


def test_crud_and_generated_fields(browsers):
    owner, _ = browsers
    owner.post("/api/terms")
    for prohibited in ("photo", "phone", "email", "name"):
        assert owner.post("/api/personas", json={**TRACKING, prohibited: "invalide"}).status_code == 422
    assert owner.get("/api/personas").json() == []

    response = owner.post("/api/personas", json=TRACKING)
    assert response.status_code == 201
    persona = response.json()
    profile = persona["profile"]
    assert set(profile) == {"name", "username", "bio", "interests"}
    assert all(value.startswith("FICTIF") for value in (profile["name"], profile["username"], profile["bio"], *profile["interests"]))
    assert all(persona[key] == value for key, value in TRACKING.items())
    assert persona["expired"] is False
    url = f"/api/personas/{persona['id']}"
    assert owner.get(url).json() == persona
    assert owner.get("/api/personas").json() == [persona]

    previous_day = (datetime.now(timezone.utc).date() - timedelta(days=1)).isoformat()
    response = owner.put(url, json={**TRACKING, "objective": "Objectif corrigé", "end_date": previous_day})
    assert response.status_code == 200
    updated = response.json()
    assert updated["expired"] is True and updated["objective"] == "Objectif corrigé"
    assert updated["profile"] == profile
    assert owner.post(f"{url}/journal", json={"action": "Contrôle de la fiche"}).status_code == 201
    journal = owner.get(url).json()["journal"]
    assert [entry["action"] for entry in journal] == ["Persona créé", "Suivi modifié", "Contrôle de la fiche"]
    assert all(datetime.fromisoformat(entry["at"]).utcoffset() == timedelta(0) for entry in journal)
    assert [entry["at"] for entry in journal] == sorted(entry["at"] for entry in journal)

    response = owner.post("/api/search", json={"query": profile["username"], "type": "username"})
    assert response.status_code == 200 and response.json()["query"]["value"] == profile["username"]
    assert owner.delete(url).status_code == 204
    assert owner.get(url).status_code == 404
    assert owner.get("/api/personas").json() == []


def test_personas_isolation_and_erase_me(browsers):
    owner, other = browsers
    owner.post("/api/terms")
    other.post("/api/terms")
    persona = owner.post("/api/personas", json=TRACKING).json()
    url = f"/api/personas/{persona['id']}"
    sid = owner.cookies.get("pandite_sid")
    assert other.get("/api/personas").json() == []
    assert other.get(url).status_code == 404
    assert other.put(url, json=TRACKING).status_code == 404
    assert other.post(f"{url}/journal", json={"action": "Tentative"}).status_code == 404
    assert other.delete(url).status_code == 404
    assert owner.get(url).json() == persona

    other_persona = other.post("/api/personas", json=TRACKING).json()
    assert owner.delete("/api/me").status_code == 204
    with store._connect() as con:
        assert con.execute("SELECT id FROM personas WHERE sid=?", (sid,)).fetchall() == []
    owner.post("/api/terms")
    assert owner.get("/api/personas").json() == []
    assert other.get("/api/personas").json() == [other_persona]


def test_persona_purge_uses_end_date_and_deletes_journal(browsers, monkeypatch):
    owner, _ = browsers
    monkeypatch.setattr(store, "HISTORY_DAYS", 7)
    owner.post("/api/terms")
    old = owner.post("/api/personas", json={**TRACKING, "end_date": "2026-03-01"}).json()
    kept = owner.post("/api/personas", json={**TRACKING, "end_date": "2026-03-02"}).json()
    assert owner.post(f"/api/personas/{old['id']}/journal", json={"action": "Note à purger"}).status_code == 201

    cutoff = datetime.combine(date(2026, 3, 9), time.min, timezone.utc).timestamp()
    store.purge(now=cutoff)
    assert owner.get(f"/api/personas/{old['id']}").status_code == 200
    store.purge(now=cutoff + 1)
    assert [p["id"] for p in owner.get("/api/personas").json()] == [kept["id"]]
    with store._connect() as con:
        assert con.execute("SELECT id FROM personas WHERE journal_json LIKE '%Note à purger%'").fetchall() == []

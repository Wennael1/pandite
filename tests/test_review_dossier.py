"""Relecture (validé / faux positif, motif, note) et dossier (notes, cadrage), hors ligne."""
import asyncio
import time

import pytest
from fastapi.testclient import TestClient

from app.core import store
from app.core.models import InputType, Query, Result
from app.core.registry import ModuleSpec
from app.core.runner import run_module

KEY = "account|exemple.test|fictif_42"


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr("app.core.sessions.DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "pandite.db")
    from app.main import app
    with TestClient(app) as c:
        c.post("/api/terms")
        yield c


def test_review_requires_terms(tmp_path, monkeypatch):
    monkeypatch.setattr("app.core.sessions.DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "pandite.db")
    from app.main import app
    with TestClient(app) as c:
        assert c.put("/api/reviews", json={"key": KEY}).status_code == 403


def test_review_verdict_needs_a_reason(client):
    r = client.put("/api/reviews", json={"key": KEY, "verdict": "false_positive", "reason": "  "})
    assert r.status_code == 422 and "motif" in r.text
    assert client.put("/api/reviews", json={"key": KEY, "verdict": "maybe", "reason": "x"}).status_code == 422


def test_review_roundtrip_note_only_and_clear(client):
    r = client.put("/api/reviews", json={"key": KEY, "verdict": "false_positive",
                                          "reason": "homonyme : autre pays", "note": " à revoir "})
    assert r.status_code == 200 and r.json()["review"]["note"] == "à revoir"
    got = client.get("/api/reviews").json()[KEY]
    assert got["verdict"] == "false_positive" and got["reason"] == "homonyme : autre pays"
    client.put("/api/reviews", json={"key": KEY, "note": "note seule"})
    assert client.get("/api/reviews").json()[KEY]["verdict"] is None
    assert client.put("/api/reviews", json={"key": KEY}).json()["review"] is None
    assert client.get("/api/reviews").json() == {}


def test_dossier_roundtrip_expiry_and_reset(client):
    assert client.get("/api/dossier").json()["notes"] == ""
    body = {"notes": "Hypothèse : même personne.", "framing": {
        "objective": "Mesurer mon exposition", "legal_basis": "Recherche sur soi-même",
        "consent": "Personne concernée = analyste", "recipient": "Moi", "end_date": "2000-01-31"}}
    assert client.put("/api/dossier", json=body).status_code == 200
    got = client.get("/api/dossier").json()
    assert got["framing"]["legal_basis"] == "Recherche sur soi-même" and got["expired"] is True
    assert client.put("/api/dossier", json={"framing": {"end_date": "pas une date"}}).status_code == 422
    client.put("/api/reviews", json={"key": KEY, "note": "x"})
    assert client.delete("/api/dossier").status_code == 204
    assert client.get("/api/dossier").json()["notes"] == "" and client.get("/api/reviews").json() == {}


def test_framing_keeps_legacy_and_later_versions(client):
    sid = client.cookies.get("pandite_sid")
    with store._connect() as con:
        con.execute("INSERT INTO dossier VALUES (?, ?, ?)", (sid, '{"framing":{"objective":"Finalité fictive"}}', 1730000000))
    legacy = client.get("/api/dossier").json()["framing_versions"]
    assert legacy == [{"at": "2024-10-27T03:33:20Z", "framing": {"objective": "Finalité fictive"}}]

    new = {"mandate": "Mission fictive", "scope": "Deux profils fictifs", "recipient": "Service fictif",
           "end_date": "2028-04-30"}
    saved = client.put("/api/dossier", json={"framing": new}).json()["framing_versions"]
    assert len(saved) == 2 and saved[0] == legacy[0]
    assert saved[1]["framing"] == {**legacy[0]["framing"], **new}
    assert saved[1]["at"].endswith("Z") and saved[1]["at"] > saved[0]["at"]
    client.put("/api/dossier", json={"notes": "Note fictive"})
    assert client.put("/api/dossier", json={"framing": new}).json()["framing_versions"] == saved


def test_reviews_are_per_visitor_and_erased(client):
    client.put("/api/reviews", json={"key": KEY, "verdict": "validated", "reason": "même avatar"})
    client.put("/api/dossier", json={"notes": "n"})
    asyncio.run(store.review_set("z" * 43, KEY, "validated", "autre visiteur"))
    assert client.get("/api/reviews").json()[KEY]["reason"] == "même avatar"
    assert client.delete("/api/me").status_code == 204
    assert asyncio.run(store.reviews_list("z" * 43))[KEY]["reason"] == "autre visiteur"
    with store._connect() as con:
        assert con.execute("SELECT COUNT(*) FROM reviews").fetchone()[0] == 1
        assert con.execute("SELECT COUNT(*) FROM dossier").fetchone()[0] == 0


def test_purge_removes_old_reviews_and_dossiers(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "pandite.db")
    asyncio.run(store.review_set("a" * 43, KEY, "validated", "motif"))
    asyncio.run(store.dossier_save("a" * 43, {"notes": "n"}))
    store.purge(now=time.time() + (store.HISTORY_DAYS + 1) * 86400)
    assert asyncio.run(store.reviews_list("a" * 43)) == {} and asyncio.run(store.dossier_get("a" * 43)) == {}


def test_results_carry_their_stable_key():
    async def fake(query, client):
        return [Result(module="fake", platform="Exemple", exists=True, category="account",
                       url="https://exemple.test/fictif_42")]

    query = Query(raw="fictif_42", type=InputType.USERNAME, value="fictif_42")
    [r] = asyncio.run(run_module(ModuleSpec("fake", frozenset({InputType.USERNAME}), fake, 5), query, None))
    assert r.data["_key"] == KEY

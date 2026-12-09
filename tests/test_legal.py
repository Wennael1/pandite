"""Cadre légal : conditions d'utilisation, conservation limitée, droit à l'effacement (hors ligne)."""
import asyncio
import json
import sys
import time
from contextlib import nullcontext

import pytest
from fastapi.testclient import TestClient

from app.core import config, store


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr("app.core.sessions.DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "pandite.db")
    from app.main import app
    with TestClient(app) as c:
        yield c


def test_search_refused_until_terms_accepted(client):
    assert client.get("/api/terms").json()["accepted"] is False
    for path in ("/api/search", "/api/search/stream"):
        r = client.post(path, json={"query": "jdupont"})
        assert r.status_code == 403 and "conditions" in r.json()["detail"]
    assert client.post("/api/terms").json() == {"accepted": True, "version": config.TERMS_VERSION}
    assert client.get("/api/terms").json()["accepted"] is True
    # accord accepté : la requête passe la garde (422 = entrée refusée, pas 403)
    assert client.post("/api/search", json={"query": "!!", "type": "username"}).status_code == 422


def test_bench_accepts_terms_and_reuses_session(client, monkeypatch, capsys):
    from scripts import bench

    targets = ["pseudo-invente-a", "pseudo-invente-b"]
    monkeypatch.setattr(sys, "argv", ["bench", *targets])
    monkeypatch.setattr(bench, "Client", lambda **kwargs: nullcontext(client))
    monkeypatch.setattr("app.main.modules_for", lambda *args: [])  # aucune requête externe

    bench.main()

    assert [json.loads(line)["target"] for line in capsys.readouterr().out.splitlines()] == targets
    assert client.get("/api/terms").json()["accepted"] is True
    assert {row["query"] for row in client.get("/api/history").json()} == set(targets)


def test_plain_search_is_recorded_in_history(client):
    """POST /api/search enregistre l'historique comme /api/search/stream (aucun module lancé ici)."""
    client.post("/api/terms")
    r = client.post("/api/search", json={"query": "jdupont", "type": "username", "modules": ["aucun"]})
    assert r.status_code == 200
    assert [h["query"] for h in client.get("/api/history").json()] == ["jdupont"]


def test_new_terms_version_asks_again(client, monkeypatch):
    client.post("/api/terms")
    monkeypatch.setattr("app.core.sessions.TERMS_VERSION", "nouvelle-version")
    assert client.get("/api/terms").json()["accepted"] is False


def test_erase_me_removes_everything(client, tmp_path):
    client.post("/api/terms")
    client.put("/api/account/keys/github", json={"value": "ghp_secret"})
    sid = client.cookies.get("pandite_sid")
    asyncio.run(store.history_add(sid, "a@b.c", "email", time.time(), 1.0, {}))
    assert (tmp_path / "data" / "sessions" / sid).is_dir()
    r = client.delete("/api/me")
    assert r.status_code == 204
    assert not (tmp_path / "data" / "sessions" / sid).exists()
    assert asyncio.run(store.history_list(sid)) == []


def test_old_history_and_expired_cache_are_purged(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "pandite.db")
    store.init()
    now = time.time()
    old = now - (config.HISTORY_DAYS + 1) * 86400
    asyncio.run(store.history_add("s", "ancienne", "username", old, 1.0, {}))
    asyncio.run(store.history_add("s", "recente", "username", now, 1.0, {}))  # purge au passage
    asyncio.run(store.cache_set("m", "k", {"v": 1}, ttl=-1))
    store.purge()
    assert [h["query"] for h in asyncio.run(store.history_list("s"))] == ["recente"]
    with store._connect() as con:
        assert con.execute("SELECT COUNT(*) FROM cache").fetchone()[0] == 0


def test_legal_page_served(client):
    r = client.get("/mentions-legales")
    assert r.status_code == 200 and "RGPD" in r.text and "226-18" in r.text

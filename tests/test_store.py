"""Stockage SQLite : cache, quotas, historique par visiteur (hors ligne)."""
import asyncio
import sqlite3
import time

import pytest

from app.core import store


@pytest.fixture()
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "pandite.db")
    store.init()
    return tmp_path / "pandite.db"


def test_cache_ttl(db, monkeypatch):
    asyncio.run(store.cache_set("github", "a@b.c", {"login": "x"}, ttl=60))
    assert asyncio.run(store.cache_get("github", "a@b.c")) == {"login": "x"}
    real = time.time
    monkeypatch.setattr(store.time, "time", lambda: real() + 61)
    assert asyncio.run(store.cache_get("github", "a@b.c")) is None


def test_quota_refuses_eleventh_call(db, monkeypatch):
    got = [asyncio.run(store.take_quota("github_search", 10, 60)) for _ in range(11)]
    assert got == [True] * 10 + [False]
    real = time.time
    monkeypatch.setattr(store.time, "time", lambda: real() + 61)  # nouvelle fenêtre
    assert asyncio.run(store.take_quota("github_search", 10, 60)) is True


def test_db_survives_restart_and_history_is_per_visitor(db):
    now = time.time()
    asyncio.run(store.history_add("sidA", "a@b.c", "email", now, 2.0, {"confirmé": 1}))
    asyncio.run(store.history_add("sidB", "secret@b.c", "email", now, 2.0, {}))
    store.init()  # redémarrage : la table existe déjà, rien n'est perdu
    assert db.exists()
    mine = asyncio.run(store.history_list("sidA"))
    assert [h["query"] for h in mine] == ["a@b.c"] and mine[0]["summary"] == {"confirmé": 1}


def test_history_filters_excluded_observations_on_read(db):
    observations = [
        {"module": "wmn_all", "platform": "HudsonRock"},
        {"module": "wmn_all · autre_pseudo", "platform": "StackOverflow"},
        {"module": "maigret, wmn", "platform": "RubyGems"},
        {"module": "autre_source", "platform": "StackOverflow"},
        {"module": "wmn", "platform": "Exemple"},
    ]
    row_id = asyncio.run(store.history_add("sidA", "pseudo_fictif", "username", time.time(),
                                          0.1, {}, observations=observations))
    history = asyncio.run(store.history_get("sidA", row_id))
    assert history["observations"] == observations[-2:]


def test_legacy_shared_cache_is_discarded_on_migration(tmp_path, monkeypatch):
    path = tmp_path / "legacy.db"
    monkeypatch.setattr(store, "DB_PATH", path)
    with sqlite3.connect(path) as con:
        con.execute("CREATE TABLE cache (module TEXT, key TEXT, value_json TEXT, expires_at REAL)")
        con.execute("INSERT INTO cache VALUES (?, ?, ?, ?)",
                    ("github_email", "target@example.com", '"legacy"', time.time() + 600))
    store.init()
    assert asyncio.run(store.cache_get("github_email", "target@example.com")) is None

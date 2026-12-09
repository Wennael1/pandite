"""Cadre légal : conditions d'utilisation, conservation limitée, droit à l'effacement (hors ligne)."""
import asyncio
import json
import os
import sys
import time
from contextlib import nullcontext

import pytest
import httpx
from fastapi.testclient import TestClient

from app.core import config, store
from app.core.sessions import Session, set_current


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
    mine, other = Session(sid), Session("p" * 43)

    async def seed():
        for owner in (mine, other):
            set_current(owner)
            await store.cache_set("nominatim", "1.00000,2.00000", owner.sid, 600)
            await store.cache_set("github_email", "target@example.com", owner.sid, 600)

    asyncio.run(seed())
    icons = mine.dir / "icons"
    icons.mkdir()
    (icons / "example.com.bin").write_bytes(b"test-icon")
    asyncio.run(store.history_add(sid, "a@b.c", "email", time.time(), 1.0, {}))
    assert (tmp_path / "data" / "sessions" / sid).is_dir()
    r = client.delete("/api/me")
    assert r.status_code == 204
    assert not (tmp_path / "data" / "sessions" / sid).exists()
    assert asyncio.run(store.history_list(sid)) == []
    with store._connect() as con:
        assert con.execute("SELECT sid, module FROM cache ORDER BY module").fetchall() == [
            (other.sid, "github_email"), (other.sid, "nominatim"),
        ]


def test_periodic_purge(client, tmp_path, monkeypatch):
    from app import main

    monkeypatch.setattr(main, "PURGE_INTERVAL", 0.01)
    monkeypatch.setattr(store, "HISTORY_DAYS", 1)
    monkeypatch.setattr("app.core.icons.HISTORY_DAYS", 1)

    async def check():
        now = time.time()
        with store._connect() as con:
            con.execute("INSERT INTO history (sid, started_at) VALUES (?, ?)", ("old", now - 86401))
        visitor = Session("t" * 43)
        set_current(visitor)
        await store.cache_set("nominatim", "old", "test", -1)
        icon = visitor.dir / "icons" / "example.com.bin"
        icon.parent.mkdir(parents=True)
        icon.touch()
        os.utime(icon, (now - 86401, now - 86401))
        stop = asyncio.Event()
        task = asyncio.create_task(main.periodic_purge(stop))
        try:
            async with asyncio.timeout(3):
                while icon.exists():
                    await asyncio.sleep(.01)
            with store._connect() as con:
                assert con.execute("SELECT COUNT(*) FROM history WHERE sid='old'").fetchone()[0] == 0
                assert con.execute("SELECT COUNT(*) FROM cache WHERE sid=?", (visitor.sid,)).fetchone()[0] == 0
        finally:
            stop.set()
            await task

    asyncio.run(check())


def test_erase_waits_for_in_progress_session_cache_write(tmp_path, monkeypatch):
    from app.main import app

    monkeypatch.setattr("app.core.sessions.DATA_DIR", tmp_path)
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "test.db")

    async def check():
        entered, finish = asyncio.Event(), asyncio.Event()

        async def icon(domain):
            entered.set()
            await finish.wait()
            await store.cache_set("icon-test", domain, "cached", 60)
            return b"icon", "image/png"

        monkeypatch.setattr("app.main.get_icon", icon)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver") as c:
            await c.post("/api/terms")
            sid = c.cookies.get("pandite_sid")
            download = asyncio.create_task(c.get("/api/icon/example.com"))
            await entered.wait()
            erase = asyncio.create_task(c.delete("/api/me"))
            try:
                async with asyncio.timeout(3):
                    while (await c.get("/api/terms")).status_code != 409:
                        await asyncio.sleep(.01)
                assert not erase.done()
            finally:
                finish.set()
            assert (await download).status_code == 200
            assert (await erase).status_code == 204
            with store._connect() as con:
                assert con.execute("SELECT COUNT(*) FROM cache WHERE sid=?", (sid,)).fetchone()[0] == 0

    asyncio.run(check())


def test_no_icon_download_or_google_contact_before_terms(client, monkeypatch):
    calls = []

    async def icon(domain):
        calls.append(domain)
        return b"icon", "image/png"

    async def login(session, token):
        calls.append(token)
        return {"ok": True}

    monkeypatch.setattr("app.main.get_icon", icon)
    monkeypatch.setattr("app.main.ghunt.login", login)
    assert client.get("/api/icon/example.com").status_code == 403
    assert client.post("/api/account/google", json={"token": "test-token"}).status_code == 403
    assert calls == []
    client.post("/api/terms")
    assert client.get("/api/icon/example.com").status_code == 200
    assert client.post("/api/account/google", json={"token": "test-token"}).status_code == 200
    assert calls == ["example.com", "test-token"]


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


def test_search_evidence_dates_and_site_health(client, monkeypatch):
    from app.core.models import InputType, Result
    from app.core.registry import ModuleSpec

    async def demo(query, http):
        return [
            Result(module="demo", platform="Discord", domain="discord.com", exists=True,
                   url="https://discord.com/users/175928847299117063", data={"user_id": "175928847299117063"}),
            Result(module="demo", platform="Discord", exists=False),
            Result(module="demo", platform="Discord", exists=None),
            Result(module="demo", platform="Discord", exists=None, error="timeout"),
        ]

    spec = ModuleSpec("demo", frozenset({InputType.USERNAME}), demo)
    monkeypatch.setattr("app.main.modules_for", lambda *args: [spec])
    client.post("/api/terms")
    response = client.post("/api/search/stream", json={"query": "@fiction", "hypothesis": True})
    events = [json.loads(line) for line in response.text.splitlines()]
    result = events[1]["results"][0]
    assert events[-1]["type"] == "done"
    assert result["evidence_url"] == result["url"]
    from datetime import datetime
    assert datetime.fromisoformat(result["collected_at"]).utcoffset().total_seconds() == 0
    assert result["created_at"] == "2016-04-30"
    assert events[-2]["confirmations"][result["data"]["_id"]]["level"] == "possible"

    asyncio.run(store._write(store._record_site_health, "old", [("site", "success", 1)], time.time() - 8 * 86400))
    response = client.get("/api/health/sites").json()
    assert response["days"] == 7
    [site] = response["sites"]
    assert {k: site[k] for k in ("module", "site", "total", "success", "unknown", "error")} == {
        "module": "demo", "site": "Discord", "total": 4, "success": 2, "unknown": 1, "error": 1,
    }
    assert site["avg_latency_ms"] >= 0

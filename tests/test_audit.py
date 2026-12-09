"""Journal d'audit d'une recherche (app/core/audit.py), hors ligne."""
import asyncio
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core import audit, store
from app.core.models import InputType, Query, Result
from app.core.registry import ModuleSpec
from app.core.runner import run_module


def _run() -> dict:
    return {"requests": [], "requests_total": 0, "cache": []}


def test_utc_now_is_iso_with_z():
    value = audit.utc_now()
    assert value.endswith("Z") and "T" in value and len(value) == 24


def test_clean_url_removes_secrets_and_rejects_credentials():
    assert audit.clean_url("https://api.example.test/u?name=x&access_token=s3cr3t&key=k") == \
        "https://api.example.test/u?name=x"
    assert audit.clean_url("https://api.example.test/u?monkey=1") == "https://api.example.test/u?monkey=1"
    assert audit.clean_url("https://user:pw@example.test/") is None
    assert audit.clean_url("ftp://example.test/") is None
    assert audit.clean_url("") is None and audit.clean_url(None) is None


def test_record_request_only_inside_a_run_and_capped(monkeypatch):
    assert audit.record_request("get", "https://example.test/") is None
    run = _run()
    token = audit.current_run.set(run)
    monkeypatch.setattr(audit, "MAX_REQUESTS", 2)
    try:
        first = audit.record_request("get", "https://example.test/a?token=x")
        audit.record_request("get", "https://user:pw@example.test/b")
        assert audit.record_request("get", "https://example.test/c") is None
    finally:
        audit.current_run.reset(token)
    assert first["method"] == "GET" and first["url"] == "https://example.test/a"
    assert run["requests"][1]["url"] == "(adresse masquée)"
    assert run["requests_total"] == 3 and len(run["requests"]) == 2


def test_complete_request_fills_status_redirect_error_and_duration():
    entry = {"url": "https://example.test/a"}
    audit.complete_request(entry, status=301, location="https://example.test/b", started=1.0, ended=1.25)
    assert entry == {"url": "https://example.test/a", "status": 301, "location": "https://example.test/b", "ms": 250}
    other = {"url": "https://example.test/a"}
    audit.complete_request(other, final_url="https://example.test/a")  # même URL : rien de plus
    audit.complete_request(other, error=TimeoutError())
    assert other == {"url": "https://example.test/a", "error": "TimeoutError"}
    audit.complete_request(None, status=200)  # hors recherche : sans effet


def test_record_cache_hit():
    audit.record_cache_hit("m", "k")  # hors recherche : sans effet
    run = _run()
    token = audit.current_run.set(run)
    try:
        audit.record_cache_hit("gravatar", "k")
    finally:
        audit.current_run.reset(token)
    assert run["cache"][0]["module"] == "gravatar"


def test_follow_redirects_gives_final_url_and_status():
    reqs = [
        {"url": "http://example.test/", "status": 301, "location": "https://example.test/"},
        {"url": "https://example.test/", "status": 302, "location": "https://example.test/u/x"},
        {"url": "https://example.test/u/x", "status": 200},
        {"url": "https://other.test/", "status": 404},
    ]
    out = audit.follow_redirects(reqs)
    assert out[0]["final_url"] == "https://example.test/u/x" and out[0]["final_status"] == 200
    assert out[1]["redirect"] is True and out[2]["redirect"] is True
    assert "final_url" not in out[3]


def test_follow_redirects_survives_a_loop():
    reqs = [{"url": "https://a.test/", "location": "https://b.test/"},
            {"url": "https://b.test/", "location": "https://a.test/"}]
    audit.follow_redirects(reqs)  # ne boucle pas


def test_module_version_has_file_digest_and_libraries():
    version = audit.module_version(run_module)
    assert version.startswith("pandite:") and "httpx " in version
    assert audit.module_version(len) == "inconnue"


@pytest.mark.parametrize("results, error, expected", [
    ([Result(module="m", platform="p", exists=True)], None, "ok"),
    ([Result(module="m", platform="p", exists=True), Result(module="m", platform="q", exists=None,
                                                             status_detail="quota")], None, "partial"),
    ([Result(module="m", platform="p", exists=None, status_detail="blocked")], None, "failed"),
    ([], "timeout (5s)", "timeout"),
    ([], "ValueError: x", "error"),
])
def test_module_status(results, error, expected):
    status, causes = audit.module_status(results, error)
    assert status == expected
    if expected in ("partial", "failed"):
        assert sum(causes.values()) == 1


def test_entry_for_summarises_a_run():
    query = Query(raw="exemple_fictif", type=InputType.USERNAME, value="exemple_fictif")
    run = _run()
    run["requests"].append({"url": "https://example.test/", "status": 200})
    run["requests_total"] = 1
    entry = audit.entry_for("m", "pandite:abc", query, "2026-01-01T00:00:00.000Z", 1.23456,
                            [Result(module="m", platform="p", exists=False)], run, None)
    assert entry["input"] == {"type": "username", "value": "exemple_fictif"}
    assert entry["status"] == "ok" and entry["results"] == {"notfound": 1} and entry["duration"] == 1.235
    assert entry["requests_total"] == 1 and entry["cache_hits"] == 0


def test_run_module_writes_the_journal():
    def handler(request):
        if request.url.path == "/start":
            return httpx.Response(302, headers={"location": "/profil"})
        return httpx.Response(200, text="ok")

    async def fake(query, client):
        await client.get("https://example.test/start?api_key=secret")
        return [Result(module="fake", platform="Example", exists=True, url="https://example.test/profil")]

    async def go():
        journal = []
        audit.search_log.set(journal)
        query = Query(raw="exemple_fictif", type=InputType.USERNAME, value="exemple_fictif")
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler), follow_redirects=True) as client:
            await run_module(ModuleSpec("fake", frozenset({InputType.USERNAME}), fake, 5), query, client)
        return journal

    [entry] = asyncio.run(go())
    assert entry["module"] == "fake" and entry["status"] == "ok" and entry["version"].startswith("pandite:")
    first = entry["requests"][0]
    assert first["url"] == "https://example.test/start" and first["status"] == 302
    assert first["final_url"] == "https://example.test/profil" and first["final_status"] == 200


def test_run_module_journals_timeouts():
    async def slow(query, client):
        await asyncio.sleep(1)
        return []

    async def go():
        journal = []
        audit.search_log.set(journal)
        query = Query(raw="exemple_fictif", type=InputType.USERNAME, value="exemple_fictif")
        await run_module(ModuleSpec("slow", frozenset({InputType.USERNAME}), slow, 0.01), query, None)
        return journal

    [entry] = asyncio.run(go())
    assert entry["status"] == "timeout" and entry["error"].startswith("timeout")


def test_history_keeps_journal_and_route_is_per_visitor(tmp_path, monkeypatch):
    monkeypatch.setattr("app.core.sessions.DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "pandite.db")
    from app.main import app
    with TestClient(app) as client:
        client.post("/api/terms")
        sid = client.cookies.get("pandite_sid")
        journal = [{"module": "m", "requests": []}]
        hid = asyncio.run(store.history_add(sid, "exemple_fictif", "username", time.time(), 1.0, {}, journal, []))
        other = asyncio.run(store.history_add("x" * 43, "autre", "username", time.time(), 1.0, {}, journal, []))
        r = client.get(f"/api/history/{hid}/journal")
        assert r.status_code == 200 and r.json()["journal"] == journal
        assert client.get(f"/api/history/{other}/journal").status_code == 404

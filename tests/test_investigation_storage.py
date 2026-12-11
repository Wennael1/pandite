"""Conservation, cloisonnement et import des dossiers sans collecte externe."""
import asyncio
import io
import json
import stat
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from app.core import bundle, investigation_import as imports, investigation_storage as inv, store
from app.core.bundle_verify import sha256
from app.core.models import InputType, Result
from app.core.registry import ModuleSpec

TARGET = {"type": "username", "value": "alias_fictif"}
RESULT = {"module": "source_fictive", "platform": "Plateforme fictive", "exists": True,
          "data": {"note": "information-fictive-confidentielle", "_key": "cle-fictive"}}
EXPORT = {"generated_at": "2026-01-02T03:04:05Z", "meta": {"case": "Cas fictif", "notes": "Notes fictives"},
          "rows": [{"query": TARGET, "result": RESULT, "history_id": 121}]}


@pytest.fixture
def clients(tmp_path, monkeypatch):
    monkeypatch.setattr("app.core.sessions.DATA_DIR", tmp_path)
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "pandite.db")
    from app.main import app
    with TestClient(app) as one:
        two = TestClient(app)
        one.post("/api/terms")
        two.post("/api/terms")
        yield one, two
        two.close()


def dossier(client, name="Dossier fictif"):
    response = client.post("/api/dossiers", json={"name": name})
    assert response.status_code == 201, response.text
    return "/api/dossiers/" + response.json()["id"]


def test_results_in_both_search_flows_are_encrypted_and_scoped(clients, monkeypatch):
    one, two = clients

    async def source(*_):
        return [Result(**RESULT)]

    monkeypatch.setattr("app.main.modules_for", lambda *_: [ModuleSpec("source_fictive", {InputType.USERNAME}, source)])
    req = {"query": TARGET["value"], "type": TARGET["type"]}
    direct = one.post("/api/search", json=req).json()
    stream = one.post("/api/search/stream", json=req)
    saved = [direct["history_id"], json.loads(stream.text.splitlines()[-1])["history_id"]]
    for history_id in saved:
        url = f"/api/history/{history_id}/results"
        assert one.get(url).json()["results"][0]["data"]["note"] == RESULT["data"]["note"]
        assert two.get(url).status_code == 404
        assert two.delete(f"/api/history/{history_id}").status_code == 404
    assert one.get("/api/history", params={"limit": 1, "offset": 1}).json()[0]["id"] == saved[0]
    with store._connect() as con:
        assert con.execute("PRAGMA secure_delete").fetchone()[0] == 1
        for (payload,) in con.execute("SELECT payload FROM history_results"):
            assert isinstance(payload, bytes) and RESULT["data"]["note"].encode() not in payload
    assert one.delete(f"/api/history/{saved[0]}").status_code == 204
    assert one.get(f"/api/history/{saved[0]}/results").status_code == 404
    store.purge(time.time() + (store.HISTORY_DAYS + 1) * 86400)
    assert one.get(f"/api/history/{saved[1]}/results").status_code == 404


def test_session_and_object_cascades_and_quotas(clients, monkeypatch):
    one, two = clients
    monkeypatch.setattr(inv, "MAX_HISTORY", 2)
    monkeypatch.setattr(inv, "MAX_DOSSIERS", 2)
    sid = one.cookies.get("pandite_sid")

    def search():
        return asyncio.run(store.history_add(sid, "alias_fictif", "username", time.time(), 1, {},
                                             results={"results": [RESULT]}))

    first = search()
    path = dossier(one)
    item = {"result": RESULT, "query": TARGET, "history_id": first, "evidence": "Lien fictif"}
    assert one.patch(path, json={"items": [["k", item]], "notes": "Enquête fictive",
                                 "review": {"key": "cle-fictive", "note": "Relecture fictive"},
                                 "review_history_id": first}).is_success
    assert two.get(path).status_code == two.patch(path, json={"name": "Autre"}).status_code == 404
    assert two.put(path + "/active").status_code == two.delete(path).status_code == 404
    assert two.post(path + "/import", content=b"archive invalide").status_code == 404
    unrelated = dossier(two, "Dossier de la seconde session")
    recent, latest = search(), search()
    assert one.get(f"/api/history/{first}/results").status_code == 404
    assert one.get(path).json()["items"] == []
    assert one.get(path).json()["reviews"] == {}
    assert one.get(path).json()["notes"] == "Enquête fictive"
    assert one.patch(path, json={"items": [["k", item]]}).status_code == 404
    assert one.patch(path, json={"name": "Renommé", "archived": True}).json()["archived"] is True
    second_path = dossier(one)
    assert one.post("/api/dossiers", json={"name": "Quota"}).status_code == 409
    assert one.delete(second_path).status_code == 204
    assert one.get(f"/api/history/{recent}/results").status_code == 200
    assert one.delete("/api/me").status_code == 204
    with store._connect() as con:
        assert con.execute("SELECT count(*) FROM investigations WHERE sid=?", (sid,)).fetchone() == (0,)
        assert con.execute("SELECT count(*) FROM history_results WHERE history_id=?", (latest,)).fetchone() == (0,)
    assert two.get(unrelated).status_code == 200


def test_local_migration_is_atomic_idempotent_and_archives_expire(clients):
    one, _ = clients
    sid = one.cookies.get("pandite_sid")
    one.put("/api/dossier", json={"notes": "Ancienne note fictive", "framing": {"objective": "Ancien mandat"}})
    migration = {"items": json.dumps([["k", {"result": RESULT, "query": TARGET}]]), "meta": "{corrompu"}
    with ThreadPoolExecutor(2) as pool:
        def migrate(_):
            with TestClient(one.app, cookies={"pandite_sid": sid}) as client:
                return client.post("/api/dossiers/migration", json=migration).json()
        a, b = list(pool.map(migrate, range(2)))
    assert a == b and a["migrated"]
    path = "/api/dossiers/" + a["active_id"]
    state = one.get(path).json()
    assert state["name"] == "Dossier 1" and len(state["items"]) == 1
    assert state["meta"] == {} and state["notes"] == "Ancienne note fictive"
    assert state["framing"]["objective"] == "Ancien mandat"
    with store._connect() as con:
        [(payload,)] = con.execute("SELECT payload FROM investigations").fetchall()
        assert isinstance(payload, bytes) and b"Ancienne note fictive" not in payload
        assert con.execute("SELECT count(*) FROM dossier").fetchone() == (0,)
    one.patch(path, json={"archived": True})
    store.purge(time.time() + (store.HISTORY_DAYS + 1) * 86400)
    assert one.get(path).status_code == 404
    assert one.post("/api/dossiers/migration", json=migration).json()["active_id"] is None


def make_bundle():
    archive = bundle.Bundle()
    archive.add("rapport.html", b"<script>throw 1</script>", "rapport")
    archive.add("rapport.md", b"# Fictif", "markdown")
    archive.add("dossier.json", bundle._json({"report": EXPORT, "notes": "Note de remise"}), "dossier")
    png, html = b"PNG fictif", b"<script>throw 1</script>"
    archive.add_capture({"title": "Capture fictive", "result_key": "cle-fictive", "png_sha256": sha256(png),
                         "html_sha256": sha256(html)}, png, html)
    archive.add("journal/recherche-42.json", bundle._json({
        "id": 42, "query": "alias_fictif", "type": "username", "journal": []}), "journal")
    return archive.build(generated_at=bundle.utc_now(), redacted=False, tool_version="fictif")[0]


def changed_archive(raw, change=None, extra=None):
    output = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(raw)) as original, zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as edited:
        for name in original.namelist():
            edited.writestr(name, original.read(name) if name != change else "pièce modifiée".encode())
        if extra is not None:
            edited.writestr(extra, b"fictif")
    return output.getvalue()


def test_import_json_and_zip_regenerates_ids_and_refuses_bad_files(clients, monkeypatch):
    one, two = clients
    created = one.post("/api/dossiers/import", content=json.dumps(EXPORT))
    assert created.status_code == 201, created.text
    path = "/api/dossiers/" + created.json()["id"]
    raw = make_bundle()
    imported = one.post(path + "/import", content=raw)
    assert imported.status_code == 201, imported.text
    state = one.get(path).json()
    assert "Notes fictives" in state["notes"] and "Note de remise" in state["notes"]
    assert len(state["items"]) == 2 and state["items"][0][0] != state["items"][1][0]
    assert all("history_id" not in item and item["result"]["data"]["_key"] != "cle-fictive" for _, item in state["items"])
    [journal] = state["journals"]
    assert journal["id"] != 42 and journal["target"]["value"] == TARGET["value"]
    captures_url = "/api/captures"
    dossier_id = path.rsplit("/", 1)[1]
    [capture] = one.get(captures_url, params={"dossier_id": dossier_id}).json()["items"]
    assert capture["imported"] and capture["result_key"] == state["items"][1][1]["result"]["data"]["_key"]
    html = one.get(f"{captures_url}/{capture['id']}/html")
    assert html.headers["content-disposition"].startswith("attachment")
    assert html.content == b"<script>throw 1</script>"
    assert two.get(captures_url, params={"dossier_id": dossier_id}).status_code == 404
    assert one.post(path + "/import", content=b'{"rows":[],"meta":{"intrus":4}}').status_code == 422
    altered = one.post(path + "/import", content=changed_archive(raw, change="dossier.json"))
    assert altered.status_code == 422 and "altéré" in altered.json()["detail"]
    link = zipfile.ZipInfo("lien")
    link.create_system = 3
    link.external_attr = (stat.S_IFLNK | 0o777) << 16
    for extra in ("../dossier.json", "/dossier.json", "C:/dossier.json", link):
        assert one.post(path + "/import", content=changed_archive(raw, extra=extra)).status_code == 422
    monkeypatch.setattr(imports, "MAX_EXPANDED", 128)
    assert one.post(path + "/import", content=raw).status_code == 413
    monkeypatch.setattr(imports, "MAX_EXPANDED", 64 * 1024 * 1024)
    monkeypatch.setattr(imports, "MAX_FILES", 2)
    assert one.post(path + "/import", content=raw).status_code == 413
    monkeypatch.setattr("app.investigation_routes.MAX_UPLOAD", 128)
    assert one.post(path + "/import", content=raw).status_code == 413
    assert one.get(path).json() == state


def test_dossier_timeline_exposes_linked_search_and_own_note_dates(clients):
    one, two = clients
    path = dossier(one)
    initial = one.get(path).json()
    assert "notes_updated_at" not in initial
    assert initial["history_ids"] == []

    sid = one.cookies.get("pandite_sid")
    started = time.time() - 10
    history_id = asyncio.run(store.history_add(
        sid, TARGET["value"], TARGET["type"], started, 0.1, {}, results={"query": TARGET, "results": [RESULT]},
    ))
    linked = one.patch(path, json={"review": {"key": "cle-fictive", "note": "Note de relecture fictive"},
                                   "review_history_id": history_id, "notes": "Note du dossier fictive"})
    assert linked.is_success, linked.text
    data = linked.json()
    assert data["history_ids"] == [history_id]
    assert data["reviews"]["cle-fictive"]["updated_at"] >= started
    assert data["notes_updated_at"] >= started
    renamed = one.patch(path, json={"name": "Dossier fictif renommé", "notes": data["notes"]}).json()
    assert renamed["notes_updated_at"] == data["notes_updated_at"]
    assert one.get(f"/api/history/{history_id}/results").json()["started_at"] == started
    assert two.get(f"/api/history/{history_id}/results").status_code == 404
    assert one.patch(path, json={"notes": ""}).json()["notes_updated_at"] is None

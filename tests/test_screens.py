"""Écrans Historique, Rapport et Modules : routes, historique du serveur, dossier réordonnable (hors ligne)."""
import asyncio
import json
import re
import shutil
import subprocess
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.core import store
from app.core.sessions import Session

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr("app.core.sessions.DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "pandite.db")
    from app.main import app
    with TestClient(app) as c:
        yield c


@pytest.mark.parametrize("path, title, script", [
    ("/historique", "<h1>Historique</h1>", "/static/js/historique.js"),
    ("/rapport", "<h1>Rapport</h1>", "/static/js/rapport.js"),
    ("/modules", "<h1>Modules</h1>", "/static/js/modules.js"),
])
def test_screen_pages_are_served_like_the_others(client, path, title, script):
    page = client.get(path)
    assert page.status_code == 200 and page.headers["content-type"].startswith("text/html")
    assert page.headers["cache-control"] == "no-store"
    assert page.headers["x-frame-options"] == "DENY"
    assert title in page.text and script in page.text
    assert re.search(r'<script src="/static/shell.js\?v=\d+"></script>', page.text) and 'id="contenu"' in page.text


def test_menu_points_to_screens_and_redirects_old_anchors(client):
    shell = client.get("/static/shell.js").text
    for path in ("/historique", "/rapport", "/modules"):
        assert f'"{path}"' in shell
    assert '"#historique": "/historique"' in shell and "location.replace" in shell
    assert '"/#historique"' not in shell and "aria-current" in shell
    index = client.get("/").text
    for gone in ("history-dialog", "report-dialog", "modules-dialog"):
        assert gone not in index  # fenêtres remplacées par les écrans
    assert 'id="report-btn"' in index and 'id="report-count"' in index and 'href="/modules"' in index
    assert "/static/js/terms.js" in index


def test_history_lists_cancelled_and_deletes_only_own_searches(client):
    client.post("/api/terms")
    sid = client.cookies.get("pandite_sid")
    now = time.time()
    done = asyncio.run(store.history_add(sid, "pseudo_fictif", "username", now - 10, 2.5,
                                         {"confirmé": 2, "possible": 3}))
    cancelled = asyncio.run(store.history_add(sid, "pseudo_fictif", "username", now, 1.0, {}, cancelled=True))
    other = asyncio.run(store.history_add("o" * 43, "autre_fictif", "username", now, 1.0, {}))
    rows = client.get("/api/history").json()
    assert [(r["id"], r["cancelled"]) for r in rows] == [(cancelled, True), (done, False)]
    assert rows[1]["summary"] == {"confirmé": 2, "possible": 3} and rows[1]["duration"] == 2.5
    assert [r["id"] for r in client.get("/api/history?limit=1").json()] == [cancelled]
    assert client.get("/api/history?limit=0").status_code == 422
    assert client.delete(f"/api/history/{other}").status_code == 404  # recherche d'un autre navigateur
    assert client.delete(f"/api/history/{done}").status_code == 204
    assert [r["id"] for r in client.get("/api/history").json()] == [cancelled]
    assert client.get(f"/api/history/{done}/journal").status_code == 404
    assert [r["id"] for r in asyncio.run(store.history_list("o" * 43))] == [other]


def test_cancelled_stream_is_recorded_as_cancelled(client, monkeypatch):
    from app.core.models import InputType
    from app.core.registry import ModuleSpec
    from app.main import SearchRequest, search_stream

    async def slow(query, http):
        await asyncio.sleep(30)
        return []

    monkeypatch.setattr("app.main.modules_for", lambda *args: [ModuleSpec("lent", frozenset({InputType.USERNAME}), slow)])
    sid = "c" * 43

    async def run():
        session = SimpleNamespace(sid=sid, terms_accepted=lambda: True, key=Session(sid).key)
        request = SimpleNamespace(state=SimpleNamespace(session=session))
        response = await search_stream(SearchRequest(query="pseudo_fictif", type="username"), request)
        lines = response.body_iterator
        start = json.loads(await lines.__anext__())
        await lines.aclose()  # le navigateur annule : le flux est fermé avant la fin
        return start

    start = asyncio.run(run())
    assert start["type"] == "start"
    [row] = asyncio.run(store.history_list(sid))
    assert row["query"] == "pseudo_fictif" and row["cancelled"] is True


def test_modules_say_which_account_or_key_they_use(client):
    mods = {m["name"]: m for m in client.get("/api/modules").json()}
    assert mods["ghunt"]["account"] == {"name": "google", "label": "Compte Google", "required": True}
    assert mods["github_email"]["account"] == {"name": "github", "label": "Token GitHub", "required": False}
    for name in ("name_wikidata", "image_nearby"):
        assert mods[name]["account"] == {"name": "wikimedia", "label": "Contact Wikimedia", "required": True}
    assert all("account" in m for m in mods.values())
    assert mods["gravatar"]["account"] is None


HARNESS = r"""
const vm = require("node:vm");
const fs = require("node:fs");
const fields = new Map();
const field = (key) => fields.get(key) || fields.set(key, { value: "", checked: false, hidden: true, textContent: "",
  dataset: {}, focus() {} }).get(key);
const context = vm.createContext({ URL, Blob, setTimeout: () => {}, console,
  document: { querySelector: field, querySelectorAll: () => [], createElement: () => ({}) } });
for (const file of ["core", "search", "render", "redaction", "report", "evidence"]) {
  vm.runInContext(fs.readFileSync("app/static/js/" + file + ".js", "utf8"), context);
}
const run = (code) => vm.runInContext(code, context);
const result = (n, confirmation) => ({ module: "wmn", platform: "Site" + n, exists: true, category: "account", confirmation,
  url: "https://site" + n + ".example.test/fictif_42", data: { _id: "r" + n, _key: "account|site" + n + "|fictif_42" } });
run("state").query = { type: "username", value: "fictif_42" };
"""


def run_node(body: str) -> dict:
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js indisponible")
    proc = subprocess.run([node, "-e", HARNESS + body], cwd=ROOT, capture_output=True, text=True, timeout=15)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout.strip().splitlines()[-1])


def test_dossier_keeps_levels_and_evidence_when_rows_are_added_removed_or_moved():
    out = run_node("""
const [a, b, c] = [result(1, "confirmé"), result(2, "possible"), result(3, "probable")];
run("addToReport")(a); run("addToReport")(b);
const items = run("report").items, key = run("reportKey");
Object.assign(items.get(key(b)), { level: "4 — Douteuse", evidence: "homonyme : autre pays" });
run("addToReport")(c);           // ajouter une ligne
items.delete(key(a));            // en retirer une autre
const moved = run("moveReportItem")(key(c), -1);
const blocked = run("moveReportItem")(key(c), -1); // déjà en tête
run("placeReportItem")(key(a) /* absent */, null);
const rows = run("reportModel")({ persist: false, redacted: false }).rows;
console.log(JSON.stringify({ moved, blocked, rows: rows.map((r) => [r.result.platform, r.level, r.evidence]) }));
""")
    assert out["moved"] is True and out["blocked"] is False
    assert out["rows"] == [["Site3", "2 — Probablement vraie", ""],
                           ["Site2", "4 — Douteuse", "homonyme : autre pays"]]


def test_drag_and_drop_places_before_a_row_or_at_the_end():
    out = run_node("""
for (const n of [1, 2, 3, 4]) run("addToReport")(result(n, "possible"));
const key = run("reportKey"), order = () => [...run("report").items.values()].map((it) => it.result.platform);
run("placeReportItem")(key(result(4)), key(result(1)));
const first = order();
run("placeReportItem")(key(result(4)), null);
console.log(JSON.stringify({ first, last: order() }));
""")
    assert out["first"] == ["Site4", "Site1", "Site2", "Site3"]
    assert out["last"] == ["Site1", "Site2", "Site3", "Site4"]


def test_summary_draft_is_empty_for_an_empty_dossier_and_follows_levels():
    out = run_node("""
const empty = run("draftSummary")([], []);
run("addToReport")(result(1, "possible"));
const it = [...run("report").items.values()][0];
const before = run("draftSummary")(run("reportEntries")(), run("reportTargets")());
it.level = "1 — Confirmée";
const after = run("draftSummary")(run("reportEntries")(), run("reportTargets")());
const noTarget = run("draftSummary")([{ result: result(2, "possible") }], []);
console.log(JSON.stringify({ empty, before, after, noTarget }));
""")
    assert out["empty"] == ""
    assert "Point(s) d'entrée : pseudo « fictif_42 »." in out["before"] and "Aucun compte" in out["before"]
    assert "1 compte(s) rattaché(s) avec une confiance élevée : Site1." in out["after"]
    assert "Point(s) d'entrée" not in out["noTarget"] and " : ." not in out["noTarget"]

"""Interface « preuve et dossier » (app/static/js/evidence.js et report.js), sous Node, sans navigateur."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

HARNESS = r"""
const vm = require("node:vm");
const fs = require("node:fs");
const calls = [];
const fields = new Map();
const field = (key) => fields.get(key) || fields.set(key, { value: "", checked: false, hidden: true, textContent: "", dataset: {}, replaceChildren() {},
  focus() {}, showModal() { this.open = true; }, close() { this.open = false; } }).get(key);
let radios = [];
let responses = {};
const context = vm.createContext({
  URL, Blob, Event, setTimeout: () => {}, console, window: { dispatchEvent() {} },
  fetch: async (url, opts = {}) => {
    calls.push({ url, method: opts.method || "GET", body: opts.body ? JSON.parse(opts.body) : null });
    const r = responses[`${opts.method || "GET"} ${url.split("?")[0]}`] || { status: 200, body: {} };
    return { ok: r.status < 400, status: r.status, json: async () => r.body, blob: async () => new Blob([r.raw || ""]),
      headers: { get: (h) => (r.headers || {})[h] || null } };
  },
  document: {
    querySelector: (key) => key.startsWith('input[name="review-verdict"]') ? radios.find((x) => x.checked) : field(key),
    querySelectorAll: (key) => key.startsWith('input[name="review-verdict"]') ? radios : [],
    createElement: (tag) => ({ tag, children: [], click() { calls.push({ download: this.download }); },
      append(...nodes) { this.children.push(...nodes); }, classList: { add() {}, toggle() {} } }),
  },
});
for (const file of ["core", "search", "render", "redaction", "report", "evidence"]) {
  vm.runInContext(fs.readFileSync("app/static/js/" + file + ".js", "utf8"), context);
}
vm.runInContext("report.id = 'fictif'; render = () => { globalThis.rendered = (globalThis.rendered || 0) + 1; }", context);
const run = (code) => vm.runInContext(code, context);
const setVerdict = (v) => { radios = ["", "validated", "false_positive"].map((value) => ({ value, checked: value === v })); };
"""


def run_node(body: str) -> dict:
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js indisponible")
    script = HARNESS + "(async () => {\n" + body + "\n})().catch((e) => { console.error(e); process.exitCode = 1; });"
    proc = subprocess.run([node, "-e", script], cwd=ROOT, capture_output=True, text=True, timeout=15)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout.strip().splitlines()[-1])


RESULT = """{ module: "wmn", platform: "Exemple", exists: true, category: "account", confirmation: "possible",
  url: "https://exemple.test/fictif_42", data: { _id: "r1-1", _key: "account|exemple.test|fictif_42" } }"""


def test_generated_links_do_not_warn_or_count_as_failures():
    out = run_node("""
run("scheduleRender = () => {}");
run("state.modules = [{ name: 'name_links' }, { name: 'name_companies' }]");
const oldLink = { exists: null, status_detail: "error", data: { kind: "search_link" } };
const newLink = { ...oldLink, category: "link", status_detail: "info" };
const failure = { exists: null, category: "info", status_detail: "network" };
run("handle")({ type: "module", module: "name_links", results: [oldLink, newLink] });
run("handle")({ type: "module", module: "name_companies", results: [newLink, failure] });
console.log(JSON.stringify({ statuses: run("state.modules.map(m => m.status)"),
  counts: run("counts")([oldLink, newLink]), tab: run("tabForResult")(newLink) }));
""")
    assert out["statuses"] == ["ok", "warn"]
    assert out["counts"]["links"] == 2 and out["counts"]["unknown"] == 0
    assert out["tab"] == "links"


def test_review_needs_reason_then_saves_and_rejects():
    out = run_node(f"""
const r = {RESULT};
run("openReview")(r);
setVerdict("false_positive");
await run("saveReview")();
const refused = {{ error: field("#review-error").hidden, calls: calls.length }};
field("#review-reason").value = "homonyme : autre pays";
responses["PATCH /api/dossiers/fictif"] = {{ status: 200, body: {{ reviews: {{ [r.data._key]: {{ verdict: "false_positive", reason: "homonyme : autre pays", note: "" }} }} }} }};
await run("saveReview")();
console.log(JSON.stringify({{ refused, put: calls[0], bucket: run("bucket")(r), level: run("defaultLevel")(r),
  evidence: run("defaultEvidence")(r), forExport: run("reviewsFor")([r]), open: field("#review-dialog").open }}));
""")
    assert out["refused"] == {"error": False, "calls": 0}
    assert out["put"]["method"] == "PATCH" and out["put"]["body"]["review"]["verdict"] == "false_positive"
    assert out["bucket"] == "rejected" and out["level"].startswith("4")
    assert out["evidence"] == "Faux positif : homonyme : autre pays"
    assert list(out["forExport"]) == ["account|exemple.test|fictif_42"] and out["open"] is False


def test_review_server_error_is_shown_and_clearing_deletes():
    out = run_node(f"""
const r = {RESULT};
run("reviews").set(r.data._key, {{ verdict: "validated", reason: "même avatar", note: "" }});
const evidence = run("defaultEvidence")(r);
run("openReview")(r);
setVerdict("");
field("#review-reason").value = "";
responses["PATCH /api/dossiers/fictif"] = {{ status: 422, body: {{ detail: [{{ msg: "trop long" }}] }} }};
await run("saveReview")();
const err = field("#review-error").textContent;
responses["PATCH /api/dossiers/fictif"] = {{ status: 200, body: {{ reviews: {{}} }} }};
await run("saveReview")();
console.log(JSON.stringify({{ evidence, err, left: run("reviews").size }}));
""")
    assert out["evidence"] == "Validé par l'analyste : même avatar"
    assert "trop long" in out["err"] and out["left"] == 0


def test_dossier_load_save_and_reset():
    out = run_node("""
responses["POST /api/dossiers/migration"] = { status: 200, body: { migrated: true, active_id: "fictif" } };
responses["GET /api/dossiers/fictif"] = { status: 200, body: { id: "fictif", notes: "n", framing: { objective: "o" },
  reviews: { k: { verdict: "validated", reason: "r", note: "" } } } };
await run("initializeDossier")();
const loaded = { notes: run("dossier").notes, reviews: run("reviews").size };
responses["PATCH /api/dossiers/fictif"] = { status: 422, body: { detail: [{ msg: "date invalide" }] } };
const saved = await run("saveDossier")({ notes: "modification" });
const note = field("#dossier-status").textContent;
await run("resetDossier")();
console.log(JSON.stringify({ loaded, saved, note, after: { notes: run("dossier").notes, reviews: run("reviews").size },
  last: calls[calls.length - 1] }));
""")
    assert out["loaded"] == {"notes": "n", "reviews": 1}
    assert out["saved"] is False and "date invalide" in out["note"]
    assert out["after"] == {"notes": "", "reviews": 0}
    assert out["last"]["method"] == "DELETE" and out["last"]["url"] == "/api/dossiers/fictif/content"


def test_framing_fill_read_save_and_expiry():
    out = run_node("""
run("dossier").framing = { objective: "Mesurer mon exposition", legal_basis: "Recherche sur soi-même",
  consent: "", recipient: "Moi", end_date: "2000-01-31" };
run("fillFraming")();
const filled = { objective: field("#fr-objective").value, expired: !field("#framing-expired").hidden };
const unchanged = run("readFraming")();
const before = calls.length;
field("#fr-consent").value = "Personne concernée = analyste";
field("#fr-end").value = "";
responses["PATCH /api/dossiers/fictif"] = { status: 200, body: { ok: true } };
const changed = run("readFraming")();
await run("dossierWrite");
run("showFramingExpiry")();
console.log(JSON.stringify({ filled, unchanged, before, put: calls[calls.length - 1], changed,
  expired: !field("#framing-expired").hidden, rows: run("framingRows")(changed) }));
""")
    assert out["filled"] == {"objective": "Mesurer mon exposition", "expired": True}
    assert out["before"] == 0  # rien n'a changé : pas d'écriture
    assert out["put"]["method"] == "PATCH" and out["put"]["body"]["framing"]["end_date"] is None
    assert out["changed"]["consent"] == "Personne concernée = analyste" and out["expired"] is False
    assert [r[0] for r in out["rows"]] == ["Finalité", "Base légale", "Consentement", "Destinataire"]


JOURNAL = """{ id: 7, query: "fictif_42", type: "username", started_at: 1767225600, duration: 2.5, journal: [
  { module: "wmn", version: "pandite:abc", started_at: "2026-01-01T00:00:00.000Z", duration: 1.2, status: "partial",
    requests_total: 6, cache_hits: 1, requests: [
      { method: "GET", url: "https://exemple.test/fictif_42", status: 301, final_url: "https://exemple.test/u/fictif_42", final_status: 200 },
      { method: "GET", url: "https://exemple.test/u/fictif_42", status: 200, redirect: true },
      { method: "GET", url: "https://autre.test/fictif_42", error: "ConnectTimeout" } ] } ] }"""


def test_journal_attached_to_report_sections():
    out = run_node(f"""
responses["GET /api/history/7/journal"] = {{ status: 200, body: {JOURNAL} }};
responses["GET /api/history/8/journal"] = {{ status: 404, body: {{}} }};
const model = {{ meta: {{ summary: "", reco: "", framing: {{ objective: "Mesurer mon exposition" }} }}, rows: [
  {{ result: {RESULT}, query: {{ type: "username", value: "fictif_42" }}, level: "4 — Douteuse", evidence: "", history_id: 7 }},
  {{ result: {RESULT}, query: {{ type: "username", value: "fictif_42" }}, level: "4 — Douteuse", evidence: "", history_id: 8 }} ] }};
await run("attachJournals")(model);
const content = run("reportContent")(model);
const md = run("reportMarkdown")(content);
const blocks = run("journalBlocks")(model.journals);
console.log(JSON.stringify({{ n: model.journals.length, annexes: content.annexes.map((a) => a.title), md,
  rows: blocks[2].table.rows.length, cell: JSON.stringify(blocks[2].table.rows[0][5]) }}));
""")
    assert out["n"] == 1
    assert any(a.endswith("Journal d'audit de la collecte") for a in out["annexes"])
    assert "Mesurer mon exposition" in out["md"] and "pandite:abc" in out["md"]
    assert out["rows"] == 1
    cell = out["cell"]
    assert "https://exemple.test/u/fictif_42" in cell and "ConnectTimeout" in cell and "4 autre(s)" in cell
    assert "relue(s) en cache" in cell


def test_journal_is_redacted_with_the_report():
    out = run_node(f"""
field("#report-redacted").checked = true;
const j = {JOURNAL};
j.type = "phone"; j.query = "+33612345678";
j.journal[0].input = {{ type: "phone", value: "+33612345678" }};
j.journal[0].requests[0].url = "https://exemple.test/?q=%2B33612345678";
responses["GET /api/history/7/journal"] = {{ status: 200, body: j }};
const model = {{ meta: {{}}, rows: [{{ history_id: 7 }}] }};
await run("attachJournals")(model);
console.log(JSON.stringify(model.journals));
""")
    text = json.dumps(out)
    assert "612345678" not in text and "***78" in text


def test_export_server_sends_redacted_results_with_reviews():
    out = run_node(f"""
const r = {RESULT};
r.data.bio = "joindre zoe.fictive@example.org";
run("state").query = {{ type: "username", value: "fictif_42", raw: "fictif_42" }};
run("state").results = [r];
run("reviews").set(r.data._key, {{ verdict: "validated", reason: "écrit à zoe.fictive@example.org", note: "" }});
field("#export-redacted").checked = true;
run("saveBlob = (blob, name) => {{ globalThis.savedName = name; }}");
responses["POST /api/export/csv"] = {{ status: 200, body: {{}}, raw: "x" }};
await run("exportServer")("csv");
const sent = calls[calls.length - 1];
responses["POST /api/export/obsidian"] = {{ status: 500, body: {{}} }};
await run("exportServer")("obsidian");
console.log(JSON.stringify({{ sent, name: run("globalThis.savedName"), error: field("#error").textContent,
  enabled: !field("#export-obsidian").disabled }}));
""")
    body = out["sent"]["body"]
    assert out["sent"]["url"] == "/api/export/csv" and body["redacted"] is True
    assert "zoe.fictive" not in str(body) and "fictif_42" not in str(body)
    key = body["results"][0]["data"]["_key"]
    assert body["reviews"][key]["verdict"] == "validated"
    assert out["name"] == "osint.csv"
    assert "Obsidian impossible" in out["error"] and out["enabled"] is True


def test_captures_load_create_show_and_report():
    out = run_node(f"""
const r = {RESULT};
responses["GET /api/captures"] = {{ status: 200, body: {{ available: true, items: [
  {{ id: 1, result_key: r.data._key, url: r.url, final_url: r.url, status: 200, captured_at: "2026-01-01T00:00:00.000Z",
    png_sha256: "a".repeat(64), html_sha256: "b".repeat(64) }} ] }} }};
await run("loadCaptures")();
const loaded = run("capturesOf")(r).length;
responses["POST /api/captures"] = {{ status: 200, body: {{ id: 2, result_key: r.data._key, url: r.url, final_url: r.url,
  status: 200, captured_at: "2026-01-02T00:00:00.000Z", png_sha256: "c".repeat(64), html_sha256: "d".repeat(64) }} }};
const btn = {{ textContent: "Capturer", disabled: false }};
await run("captureResult")(r, btn);
const posted = calls[calls.length - 1];
responses["POST /api/captures"] = {{ status: 503, body: {{ detail: "Chromium absent" }} }};
await run("captureResult")(r, btn);
const parts = {{}};
const node = {{ _result: r, querySelector: (k) => parts[k] || (parts[k] = {{ hidden: false, replaceChildren(...xs) {{ this.children = xs; }} }}) }};
run("fillCaptures")(node, r);
const model = {{ meta: {{}}, rows: [{{ result: r, query: {{ type: "username", value: "fictif_42" }}, level: "4 — Douteuse",
  evidence: "", captures: run("capturesOf")(r) }}] }};
const md = run("reportMarkdown")(run("reportContent")(model));
console.log(JSON.stringify({{ loaded, posted, after: run("capturesOf")(r).length, error: field("#error").textContent,
  available: run("captureAvailable"), btnHidden: parts[".capture-btn"].hidden, lines: parts[".captures"].children.length,
  btn, md }}));
""")
    assert out["loaded"] == 1 and out["after"] == 2
    assert out["posted"]["body"] == {"url": "https://exemple.test/fictif_42", "result_key": "account|exemple.test|fictif_42",
                                     "dossier_id": "fictif", "history_id": None}
    assert "Chromium absent" in out["error"] and out["available"] is False
    assert out["btnHidden"] is True and out["lines"] == 2  # Chromium absent : plus de bouton, les preuves restent
    assert out["btn"] == {"textContent": "Capturer", "disabled": False}
    assert "Captures de preuve" in out["md"] and "c" * 64 in out["md"]


def test_download_bundle_full_and_redacted():
    out = run_node(f"""
run("iconData = async () => null");
run("saveBlob = (blob, name) => {{ globalThis.savedName = name; }}");
const r = {RESULT};
r.data.display_name = "Zoé Fictive";
run("state").query = {{ type: "name", value: "Zoé Fictive", raw: "Zoé Fictive" }};
run("state").historyId = 7;
run("addToReport")(r);
run("reviews").set(r.data._key, {{ verdict: "validated", reason: "même nom : Zoé Fictive", note: "" }});
run("captures").set(r.data._key, [{{ id: 3, result_key: r.data._key, url: r.url, captured_at: "2026-01-01T00:00:00Z",
  png_sha256: "a".repeat(64), html_sha256: "b".repeat(64) }}]);
field("#rm-notes").value = "Zoé Fictive a donné son accord"; // notes du dossier (fenêtre Rapport)
Object.assign(run("report").items.get(run("reportKey")(r)), {{ level: "4 — Douteuse", evidence: "" }}); // écran Rapport
responses["GET /api/history/7/journal"] = {{ status: 200, body: {{ id: 7, query: "Zoé Fictive", type: "name",
  started_at: 1767225600, duration: 1, journal: [] }} }};
responses["POST /api/bundle"] = {{ status: 200, body: {{}}, raw: "PK", headers: {{ "X-Bundle-SHA256": "f".repeat(64),
  "Content-Disposition": 'attachment; filename="osint-remise-2026-01-01.zip"' }} }};
await run("downloadBundle")();
const full = calls.filter((c) => c.url === "/api/bundle").pop().body;
const noteFull = field("#report-note").textContent;
field("#report-redacted").checked = true;
await run("downloadBundle")();
const masked = calls.filter((c) => c.url === "/api/bundle").pop().body;
responses["POST /api/bundle"] = {{ status: 413, body: {{ detail: "paquet trop lourd : retirez des captures" }} }};
await run("downloadBundle")();
console.log(JSON.stringify({{ full, noteFull, masked, name: run("globalThis.savedName"),
  error: field("#report-note").textContent }}));
""")
    full, masked = out["full"], out["masked"]
    assert full["history_ids"] == [7] and full["capture_ids"] == [3] and full["redacted"] is False
    assert "journals" not in full and "Zoé Fictive" in full["report_md"]
    assert "f" * 64 in out["noteFull"] and out["name"] == "osint-remise-2026-01-01.zip"
    assert masked["redacted"] is True and masked["capture_ids"] == []
    text = json.dumps(masked, ensure_ascii=False)
    assert "Zoé Fictive" not in text and "[Nom masqué]" in masked["dossier"]["notes"]
    assert masked["journals"][0]["target"]["value"] == "[Nom masqué]"
    assert "trop lourd" in out["error"]

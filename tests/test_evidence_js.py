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
const field = (key) => fields.get(key) || fields.set(key, { value: "", checked: false, hidden: true, textContent: "",
  focus() {}, showModal() { this.open = true; }, close() { this.open = false; } }).get(key);
let radios = [];
let responses = {};
const context = vm.createContext({
  URL, Blob, setTimeout: () => {}, console,
  fetch: async (url, opts = {}) => {
    calls.push({ url, method: opts.method || "GET", body: opts.body ? JSON.parse(opts.body) : null });
    const r = responses[`${opts.method || "GET"} ${url.split("?")[0]}`] || { status: 200, body: {} };
    return { ok: r.status < 400, status: r.status, json: async () => r.body, blob: async () => new Blob([r.raw || ""]) };
  },
  document: {
    querySelector: (key) => key.startsWith('input[name="review-verdict"]') ? radios.find((x) => x.checked) : field(key),
    querySelectorAll: (key) => key.startsWith('input[name="review-verdict"]') ? radios : [],
    createElement: (tag) => ({ tag, click() { calls.push({ download: this.download }); }, append() {}, classList: { add() {}, toggle() {} } }),
  },
});
for (const file of ["core", "render", "redaction", "report", "evidence"]) {
  vm.runInContext(fs.readFileSync("app/static/js/" + file + ".js", "utf8"), context);
}
vm.runInContext("render = () => { globalThis.rendered = (globalThis.rendered || 0) + 1; }", context);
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


def test_review_needs_reason_then_saves_and_rejects():
    out = run_node(f"""
const r = {RESULT};
run("openReview")(r);
setVerdict("false_positive");
await run("saveReview")();
const refused = {{ error: field("#review-error").hidden, calls: calls.length }};
field("#review-reason").value = "homonyme : autre pays";
responses["PUT /api/reviews"] = {{ status: 200, body: {{ review: {{ verdict: "false_positive", reason: "homonyme : autre pays", note: "" }} }} }};
await run("saveReview")();
console.log(JSON.stringify({{ refused, put: calls[0], bucket: run("bucket")(r), level: run("defaultLevel")(r),
  evidence: run("defaultEvidence")(r), forExport: run("reviewsFor")([r]), open: field("#review-dialog").open }}));
""")
    assert out["refused"] == {"error": False, "calls": 0}
    assert out["put"]["method"] == "PUT" and out["put"]["body"]["verdict"] == "false_positive"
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
responses["PUT /api/reviews"] = {{ status: 422, body: {{ detail: [{{ msg: "trop long" }}] }} }};
await run("saveReview")();
const err = field("#review-error").textContent;
responses["PUT /api/reviews"] = {{ status: 200, body: {{ review: null }} }};
await run("saveReview")();
console.log(JSON.stringify({{ evidence, err, left: run("reviews").size }}));
""")
    assert out["evidence"] == "Validé par l'analyste : même avatar"
    assert "trop long" in out["err"] and out["left"] == 0


def test_dossier_load_save_and_reset():
    out = run_node("""
responses["GET /api/dossier"] = { status: 200, body: { notes: "n", framing: { objective: "o" }, expired: false } };
responses["GET /api/reviews"] = { status: 200, body: { k: { verdict: "validated", reason: "r", note: "" } } };
await run("loadDossier")();
await run("loadReviews")();
const loaded = { notes: run("dossier").notes, reviews: run("reviews").size };
responses["PUT /api/dossier"] = { status: 422, body: { detail: [{ msg: "date invalide" }] } };
const saved = await run("saveDossier")();
const note = field("#report-note").textContent;
await run("resetDossier")();
console.log(JSON.stringify({ loaded, saved, note, after: { notes: run("dossier").notes, reviews: run("reviews").size },
  last: calls[calls.length - 1] }));
""")
    assert out["loaded"] == {"notes": "n", "reviews": 1}
    assert out["saved"] is False and "date invalide" in out["note"]
    assert out["after"] == {"notes": "", "reviews": 0}
    assert out["last"]["method"] == "DELETE" and out["last"]["url"] == "/api/dossier"

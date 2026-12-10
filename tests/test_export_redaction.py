"""Vérifie les trois sorties de l'interface sans navigateur ni serveur PDF."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]


def test_redacted_export_parity():
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js indisponible")
    script = r"""
const vm = require("node:vm");
const fs = require("node:fs");
const downloads = {};
const fields = new Map([
  ["#export-redacted", { checked: true }], ["#report-redacted", { checked: true }],
  ["#report-pdf", { textContent: "PDF" }], ["#report-note", {}],
  ["#rm-analyst", { value: "Noé Exemple" }],
]);
let pdfBody;
let blob;
class DownloadURL extends URL {
  static createObjectURL(value) { blob = value; return "blob:local"; }
  static revokeObjectURL() {}
}
const context = vm.createContext({
  URL: DownloadURL, Blob, setTimeout: () => {},
  fetch: async (url, opts) => {
    if (!url.startsWith("/api/report/pdf")) throw new Error("Requête inattendue : " + url);
    pdfBody = JSON.parse(opts.body);
    return { ok: true, blob: async () => new Blob(["%PDF"]) };
  },
  document: {
    querySelector: (key) => fields.get(key) || { value: "" },
    createElement: () => ({ click() { downloads[this.download] = blob; } }),
  },
});
for (const file of ["core", "render", "redaction", "report", "evidence"]) {
  vm.runInContext(fs.readFileSync("app/static/js/" + file + ".js", "utf8"), context);
}
const original = vm.runInContext(`
const evidence = "Zoé Exemple ; zoe.private@example.org ; zeta[at]example[dot]org ; +33 6 12 34 56 78 ; 192.0.2.197 ; 2001:db8::96ab";
const avatar = "https://cdn.example.org/public-avatar-token";
const query = { type: "name", value: "Zoé Exemple", raw: "Zoé Exemple, ville" };
const result = {
  module: "test", platform: "Plateforme", category: "info", exists: true,
  url: "https://town.example.org/notice",
  evidence_url: "https://town.example.org/?name=Zo%C3%A9+Exemple",
  data: {
    notes: evidence + " " + avatar + " https://cdn.example.org/autre.jpg",
    avatarUrl: avatar, phone_national: "612345678",
    nested: { cover_photo: "https://cdn.example.org/autre-jeton", ip: "192.0.2.197" },
  },
};
state.query = query;
state.results = [result];
state.proposedPivots = [{ type: "email", value: "zoe.private@example.org" }];
addToReport(result);
JSON.stringify({query, result});
`, context);
// niveau et preuve saisis sur l'écran Rapport : gardés avec l'élément du dossier
Object.assign(vm.runInContext("report", context).items.get("u:https://town.example.org/notice"), {
  level: "Info",
  evidence: "Zoé Exemple ; zoe.private@example.org ; zeta[at]example[dot]org ; +33 6 12 34 56 78 ; 192.0.2.197 ; 2001:db8::96ab",
});
// Aucun logo ni photo à charger pendant le test du modèle envoyé au moteur PDF.
vm.runInContext("iconData = async () => null", context);
(async () => {
  await vm.runInContext("exportJson(); downloadMarkdown(); downloadReport()", context);
  fields.get("#export-redacted").checked = false;
  fields.get("#report-redacted").checked = false;
  vm.runInContext("exportJson(); downloadMarkdown()", context);
  for (const [name, content] of Object.entries(downloads)) downloads[name] = await content.text();
  console.log(JSON.stringify({ downloads, pdfBody, original }));
})().catch((error) => { console.error(error); process.exitCode = 1; });
"""
    proc = subprocess.run([node, "-e", script], cwd=ROOT, capture_output=True, text=True, timeout=15)
    assert proc.returncode == 0, proc.stderr
    result = json.loads(proc.stdout)
    downloads = result["downloads"]
    public_json = json.loads(next(body for name, body in downloads.items() if "expurge" in name and name.endswith(".json")))
    public_md = next(body for name, body in downloads.items() if "expurge" in name and name.endswith(".md"))
    public_html = result["pdfBody"]["html"]
    assert downloads["rapport-osint-expurge.pdf"] == "%PDF"

    for output in (json.dumps(public_json, ensure_ascii=False), public_md.replace("\\", ""), public_html):
        for visible in ("[Nom masqué]", "z***@e***.org", "***78", "192.0.2.*", "2001:db8::*",
                        "https://town.example.org/notice"):
            assert visible in output
        for private in ("Zoé Exemple", "zoe.private", "zeta[at]", "+33 6 12", "192.0.2.197", "96ab",
                        "public-avatar-token", "autre-jeton", "autre.jpg", "Zo%C3%A9+Exemple"):
            assert private not in output
    assert "Noé Exemple" not in public_md + public_html
    assert public_json["results"][0]["data"]["phone_national"] == "***78"
    assert "avatarUrl" not in public_json["results"][0]["data"]
    assert "cover_photo" not in public_json["results"][0]["data"]["nested"]

    original = json.loads(result["original"])
    regular_json = json.loads(next(body for name, body in downloads.items() if "expurge" not in name and name.endswith(".json")))
    assert regular_json["query"] == original["query"]
    assert regular_json["results"] == [original["result"]]


def test_expurgation_masque_pseudo_nom_affiche_et_profils():
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js indisponible")
    code = r"""
const vm = require("node:vm");
const fs = require("node:fs");
const source = fs.readFileSync("app/static/js/redaction.js", "utf8");
const output = vm.runInNewContext(source + `
  redactExport({
    query: {type: "username", raw: "alias_fictif", value: "alias_fictif"},
    results: [{category: "account", url: "https://example.test/membre-ref",
      platform: "Camille Exemple (@alias_fictif)",
      evidence_url: "https://example.test/membre-ref?mode=public",
      data: {username: "alias_fictif", displayName: "Camille Exemple",
        notes: "alias_fictif et CAMILLE EXEMPLE", links: ["https://example.test/%61lias_fictif", "https://example.test/aide"]}}]
  })
`, {URL});
console.log(JSON.stringify(output));
"""
    result = subprocess.run([node, "-e", code], cwd=ROOT, capture_output=True, text=True, timeout=15, check=True)
    for identifier in ("alias_fictif", "%61lias_fictif", "camille exemple", "/membre-ref"):
        assert identifier not in result.stdout.lower()
    assert "https://example.test/aide" in result.stdout

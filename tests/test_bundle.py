"""Paquet de remise ZIP vérifiable hors ligne (app/core/bundle.py, bundle_verify.py, POST /api/bundle)."""
import asyncio
import io
import json
import subprocess
import sys
import time
import zipfile

import pytest
from fastapi.testclient import TestClient

from app.core import bundle, bundle_verify, report_pdf, store
from app.core.bundle_verify import sha256, verify_zip


def capture_meta(png=b"\x89PNG fictif", html=b"<html>fictif</html>"):
    return {"url": "https://exemple.test/u", "final_url": "https://exemple.test/u/", "status": 200,
            "captured_at": "2026-01-01T00:00:00.000Z", "png_sha256": sha256(png), "html_sha256": sha256(html)}


def make(**kw) -> tuple[bytes, str]:
    b = bundle.Bundle()
    b.add("rapport.md", b"# Rapport fictif\n", "rapport")
    b.add_capture(capture_meta(), b"\x89PNG fictif", b"<html>fictif</html>")
    return b.build(generated_at="2026-01-01T00:00:00Z", redacted=False, tool_version="pandite:test", **kw)


def rezip(data: bytes, change) -> bytes:
    """Recompresse le paquet après `change(files)` (simule une altération)."""
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        files = {n: z.read(n) for n in z.namelist()}
    change(files)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for n, d in files.items():
            z.writestr(n, d)
    return buf.getvalue()


def resum(files):
    """Altération « habile » : SHA256SUMS et manifeste recalculés après la modification."""
    manifest = json.loads(files["manifest.json"])
    for item in manifest["files"]:
        item["sha256"] = sha256(files[item["path"]])
        item["size"] = len(files[item["path"]])
    files["manifest.json"] = json.dumps(manifest).encode()
    files["SHA256SUMS"] = "".join(f"{sha256(d)}  {p}\n" for p, d in sorted(files.items()) if p != "SHA256SUMS").encode()


def test_build_contains_every_piece_and_verifies():
    data, fingerprint = make()
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = set(z.namelist())
        manifest = json.loads(z.read("manifest.json"))
        assert sha256(z.read("SHA256SUMS")) == fingerprint
        assert "rapport.html" in z.read("LISEZMOI.txt").decode()
    assert names == {"rapport.md", "captures/capture-01.png", "captures/capture-01.html", "captures/capture-01.json",
                     "LISEZMOI.txt", "verifier.py", "manifest.json", "SHA256SUMS"}
    assert manifest["tool_version"] == "pandite:test" and manifest["captures"][0]["png"] == "captures/capture-01.png"
    assert verify_zip(data) == ([], fingerprint)


def test_verify_detects_alterations():
    data, _ = make()
    edited = rezip(data, lambda f: f.update({"rapport.md": b"# Rapport modifie\n"}))
    assert verify_zip(edited)[0] == ["pièce modifiée (SHA-256 différent) : rapport.md"]
    missing = rezip(data, lambda f: f.pop("captures/capture-01.json"))
    assert "pièce manquante : captures/capture-01.json" in verify_zip(missing)[0]
    extra = rezip(data, lambda f: f.update({"ajout.txt": b"x"}))
    assert verify_zip(extra)[0] == ["pièce non listée dans SHA256SUMS : ajout.txt"]

    def swap_capture(files):
        files["captures/capture-01.png"] = b"\x89PNG retouche"
        resum(files)
    problems, fingerprint = verify_zip(rezip(data, swap_capture))
    assert problems == ["capture altérée depuis son acquisition : captures/capture-01.png"]
    assert fingerprint != make()[1]  # l'empreinte transmise à part ne concorde plus

    def bad_manifest(files):
        files["manifest.json"] = b"{"
        files["SHA256SUMS"] = "".join(f"{sha256(d)}  {p}\n" for p, d in sorted(files.items()) if p != "SHA256SUMS").encode()
    assert verify_zip(rezip(data, bad_manifest))[0] == ["manifest.json absent ou illisible"]


def test_verify_rejects_non_zip_and_missing_sums():
    assert verify_zip(b"pas un zip") == (["ce fichier n'est pas un ZIP lisible"], None)
    data, _ = make()
    assert verify_zip(rezip(data, lambda f: f.pop("SHA256SUMS"))) == (["SHA256SUMS absent : paquet incomplet"], None)


def test_parse_sums_and_cli(tmp_path, capsys):
    assert bundle_verify.parse_sums("aa  x.txt\n\nBB  *y.bin\n") == {"x.txt": "aa", "y.bin": "bb"}
    data, fingerprint = make()
    path = tmp_path / "paquet.zip"
    path.write_bytes(data)
    assert bundle_verify.main(["verifier.py", str(path)]) == 0
    assert fingerprint in capsys.readouterr().out
    path.write_bytes(rezip(data, lambda f: f.update({"rapport.md": b"x"})))
    assert bundle_verify.main(["verifier.py", str(path)]) == 1
    assert bundle_verify.main(["verifier.py"]) == 2


def test_embedded_verifier_runs_without_pandite(tmp_path):
    data, fingerprint = make()
    (tmp_path / "paquet.zip").write_bytes(data)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        (tmp_path / "verifier.py").write_bytes(z.read("verifier.py"))
    proc = subprocess.run([sys.executable, "-I", "verifier.py", "paquet.zip"], cwd=tmp_path,
                          capture_output=True, text=True, timeout=30)
    assert proc.returncode == 0 and "Paquet intact." in proc.stdout and fingerprint in proc.stdout


def test_bundle_limits_and_helpers(monkeypatch):
    b = bundle.Bundle()
    b.add("a", b"1", "x")
    with pytest.raises(ValueError, match="double"):
        b.add("a", b"2", "x")
    with pytest.raises(ValueError):
        b.add("SHA256SUMS", b"", "x")
    monkeypatch.setattr(bundle, "MAX_BYTES", 3)
    with pytest.raises(ValueError, match="trop lourd"):
        b.add("b", b"1234", "x")
    assert bundle.tool_version().startswith("pandite:") and len(bundle.tool_version()) == 20
    assert bundle.utc_now().endswith("Z")
    assert json.loads(bundle._json({"é": 1})) == {"é": 1}


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr("app.core.sessions.DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "pandite.db")
    from app.main import app
    with TestClient(app) as c:
        c.post("/api/terms")
        yield c


def test_bundle_route_full_and_redacted(client, monkeypatch):
    sid = client.cookies.get("pandite_sid")
    hid = asyncio.run(store.history_add(sid, "fictif_42", "username", time.time(), 1.5, {},
                                        [{"module": "wmn", "requests": [{"url": "https://exemple.test/fictif_42"}]}], []))
    png, html = b"\x89PNG fictif", b"<html>fictif</html>"
    cap = asyncio.run(store.capture_add(sid, "k", capture_meta(png, html), png, html))
    client.put("/api/dossier", json={"notes": "note fictive", "framing": {"recipient": "Moi"}})
    client.put("/api/reviews", json={"key": "k", "verdict": "validated", "reason": "même avatar"})

    async def fake_pdf(html_doc, title, classification):
        return b"%PDF-fictif"
    monkeypatch.setattr(report_pdf, "available", lambda: True)
    monkeypatch.setattr(report_pdf, "html_to_pdf", fake_pdf)
    body = {"report_html": "<html>rapport</html>", "report_md": "# rapport", "history_ids": [hid],
            "capture_ids": [cap["id"]]}
    r = client.post("/api/bundle", json=body)
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    problems, fingerprint = verify_zip(r.content)
    assert problems == [] and r.headers["x-bundle-sha256"] == fingerprint
    with zipfile.ZipFile(io.BytesIO(r.content)) as z:
        names = set(z.namelist())
        dossier = json.loads(z.read("dossier.json"))
        journal = json.loads(z.read(f"journal/recherche-{hid}.json"))
        assert z.read("rapport.pdf") == b"%PDF-fictif"
    assert "captures/capture-01.png" in names and dossier["reviews"]["k"]["reason"] == "même avatar"
    assert dossier["notes"] == "note fictive" and journal["journal"][0]["module"] == "wmn"
    assert dossier["framing_versions"] == client.get("/api/dossier").json()["framing_versions"]
    assert dossier["framing_versions"][0]["framing"]["recipient"] == "Moi"
    assert journal["started_at"].endswith("Z")

    # la remise est tracée, et un PUT du dossier ne l'efface pas
    client.put("/api/dossier", json={"notes": "autre note"})
    [delivery] = client.get("/api/dossier").json()["deliveries"]
    assert delivery["sha256"] == fingerprint and delivery["recipient"] == "Moi" and delivery["redacted"] is False

    monkeypatch.setattr(report_pdf, "available", lambda: False)
    r = client.post("/api/bundle", json={**body, "redacted": True, "journals": [{"masque": True}],
                                         "dossier": {"notes": "[Nom masqué]"}})
    with zipfile.ZipFile(io.BytesIO(r.content)) as z:
        names = set(z.namelist())
        assert json.loads(z.read("dossier.json")) == {"notes": "[Nom masqué]"}
        assert json.loads(z.read("manifest.json"))["redacted"] is True
    assert "rapport.html" in names and not any(n.startswith("captures/") for n in names)
    assert "journal/recherche-01.json" in names and 'filename="osint-expurge-' in r.headers["content-disposition"]
    assert verify_zip(r.content)[0] == []
    assert len(client.get("/api/dossier").json()["deliveries"]) == 2


def test_delivery_journal_flags_previously_delivered_descendants(client, monkeypatch):
    monkeypatch.setattr(report_pdf, "available", lambda: False)
    source = "account|origine.invalid|fictif"
    descendant = "account|secondaire.invalid|alias_fictif"
    body = {"report_html": "<p>Exemple fictif</p>", "report_md": "Exemple fictif"}
    direct = client.post("/api/bundle", json={**body, "items": [{"key": source}]})
    pivoted = client.post("/api/bundle", json={**body, "redacted": True,
                                              "items": [{"key": descendant, "ancestor_keys": [source]}]})
    unrelated = client.post("/api/bundle", json=body)
    assert all(r.status_code == 200 for r in (direct, pivoted, unrelated))
    assert client.put("/api/reviews", json={"key": source, "verdict": "false_positive",
                                           "reason": "Homonyme fictif"}).status_code == 200
    journal = client.get("/api/dossier").json()["deliveries"]
    assert [d["items_to_review"] for d in journal] == [[source], [descendant], []]
    with zipfile.ZipFile(io.BytesIO(pivoted.content)) as z:
        assert all(source.encode() not in z.read(name) for name in z.namelist())
    assert verify_zip(pivoted.content)[0] == []


def test_bundle_route_refuses_foreign_pieces_and_falls_back_to_html(client, monkeypatch):
    other = asyncio.run(store.history_add("q" * 43, "autre", "username", time.time(), 1.0, {}, [], []))
    body = {"report_html": "<html>r</html>", "report_md": "# r"}
    assert client.post("/api/bundle", json={**body, "history_ids": [other]}).status_code == 404
    assert client.post("/api/bundle", json={**body, "capture_ids": [999]}).status_code == 404

    async def broken(*a):
        raise RuntimeError("chromium en panne")
    monkeypatch.setattr(report_pdf, "available", lambda: True)
    monkeypatch.setattr(report_pdf, "html_to_pdf", broken)
    r = client.post("/api/bundle", json=body)
    assert r.status_code == 200 and "rapport.html" in zipfile.ZipFile(io.BytesIO(r.content)).namelist()
    monkeypatch.setattr(bundle, "MAX_BYTES", 10)
    assert client.post("/api/bundle", json=body).status_code == 413

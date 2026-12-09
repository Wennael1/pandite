"""Exports CSV et Obsidian (app/core/exports.py et routes), hors ligne, valeurs inventées."""
import csv
import io
import zipfile
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from app.core import exports, store
from app.core.models import InputType, Query, Result

QUERY = Query(raw="fictif_42", type=InputType.USERNAME, value="fictif_42")
KEY = "account|exemple.test|fictif_42"


def account(**kw):
    base = dict(module="wmn", platform="Exemple", exists=True, category="account", confirmation="possible",
                url="https://exemple.test/fictif_42", collected_at=datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc),
                data={"_key": KEY, "_id": "r1-1", "username": "fictif_42", "bio": "=HYPERLINK(\"x\")"})
    return Result(**{**base, **kw})


def test_small_helpers():
    assert exports.exists_label(account()) == "oui"
    assert exports.exists_label(account(exists=False)) == "non"
    assert exports.exists_label(account(exists=None)) == "inconnu"
    assert exports.iso(None) == "" and exports.iso(datetime(2026, 1, 1)) == "2026-01-01T00:00:00Z"
    assert exports.public_data(account()) == {"username": "fictif_42", "bio": '=HYPERLINK("x")'}
    assert exports.safe_cell("=1+1") == "'=1+1" and exports.safe_cell("-x") == "'-x" and exports.safe_cell(3) == "3"
    assert exports.note_name('a/b:c#d[e]|f?') == "a b c d e f" and exports.note_name("..") == "Sans titre"
    assert exports.yaml_value('dit "oui"') == '"dit \\"oui\\""' and exports.yaml_value(None) == '""'
    assert exports.yaml_value(True) == "true" and exports.yaml_value(3) == "3"
    assert exports.md_text("[[lien]] <b>\n#tag") == "\\[\\[lien\\]\\] \\<b\\> \\#tag"
    assert exports.level_label(account(), {"verdict": "false_positive"}) == "faux positif"
    assert exports.level_label(account(confirmation=None, exists=False), None) == "non trouvé"


def test_csv_has_reviews_and_neutralised_formulas():
    raw = exports.to_csv(QUERY, [account(), account(platform="Autre", exists=None, status_detail="quota",
                                                   data={})],
                         {KEY: {"verdict": "false_positive", "reason": "homonyme", "note": "+ à revoir"}})
    assert raw.startswith("﻿".encode())
    rows = list(csv.DictReader(io.StringIO(raw.decode("utf-8-sig")), delimiter=";"))
    assert rows[0]["cible"] == "fictif_42" and rows[0]["existe"] == "oui"
    assert rows[0]["decision_analyste"] == "faux positif" and rows[0]["motif"] == "homonyme"
    assert rows[0]["note"] == "'+ à revoir" and rows[0]["collecte_utc"] == "2026-01-02T03:04:05Z"
    assert '"bio": "=HYPERLINK' in rows[0]["donnees"] and "_id" not in rows[0]["donnees"]
    assert rows[1]["existe"] == "inconnu" and rows[1]["cause"] == "quota" and rows[1]["decision_analyste"] == ""


def test_account_note_frontmatter_and_review():
    note = exports.account_note(QUERY, account(via="pseudo fictif_42 (Gravatar)"),
                                {"verdict": "validated", "reason": "même avatar", "note": "ok"})
    head = note.split("---")[1]
    assert 'plateforme: "Exemple"' in head and 'decision: "validé"' in head and 'cle: "' + KEY + '"' in head
    assert "- Profil : <https://exemple.test/fictif_42>" in note and "[[Index]]" in note
    assert "Décision : validé (même avatar)" in note and "Note : ok" in note and "Trouvé via" in note


def test_obsidian_vault_has_one_note_per_account_and_an_index():
    results = [account(), account(module="maigret"), account(platform="Exemple", data={"_key": "k2"}),
               account(platform="Absent", exists=False),
               Result(module="dns_mx", platform="MX", exists=True, category="info", data={"mx": ["mx.exemple.test"]})]
    data = exports.obsidian_vault(QUERY, results, {KEY: {"verdict": "false_positive", "reason": "homonyme"}},
                                  notes="Ligne 1\n[[piège]]")
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = sorted(z.namelist())
        index = z.read("PANDITE fictif_42/Index.md").decode()
    assert names == ["PANDITE fictif_42/Exemple - fictif_42 (2).md", "PANDITE fictif_42/Exemple - fictif_42.md",
                     "PANDITE fictif_42/Exemple.md", "PANDITE fictif_42/Index.md"]
    assert "[[Exemple]] · possible" in index and "faux positif" in index
    assert index.index("[[Exemple]]") < index.index("faux positif")  # les faux positifs en dernier
    assert "**MX** (dns\\_mx)" in index and "\\[\\[piège\\]\\]" in index and "Absent" not in index


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr("app.core.sessions.DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "pandite.db")
    from app.main import app
    with TestClient(app) as c:
        c.post("/api/terms")
        yield c


def test_export_routes(client):
    body = {"query": QUERY.model_dump(mode="json"), "results": [account().model_dump(mode="json")],
            "reviews": {KEY: {"verdict": "validated", "reason": "r", "note": ""}}}
    r = client.post("/api/export/csv", json=body)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert 'filename="osint-fictif_42-' in r.headers["content-disposition"] and "validé" in r.content.decode("utf-8-sig")
    r = client.post("/api/export/obsidian", json={**body, "redacted": True})
    assert r.status_code == 200 and 'filename="osint-expurge-obsidian-' in r.headers["content-disposition"]
    assert zipfile.ZipFile(io.BytesIO(r.content)).namelist()


def test_attachment_name_is_ascii():
    from app.evidence_routes import attachment
    header = attachment("zoé/../x", "csv")["Content-Disposition"]
    assert header.isascii() and "/" not in header.split("filename=")[1]

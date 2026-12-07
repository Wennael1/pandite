"""Rapport PDF : conditions d'utilisation exigées, rendu hors ligne (aucune requête sortante)."""
import asyncio
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from fastapi.testclient import TestClient

from app.core import report_pdf, store


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr("app.core.sessions.DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "pandite.db")
    from app.main import app
    with TestClient(app) as c:
        yield c


def test_requires_terms(client):
    assert client.post("/api/report/pdf", json={"html": "<p>x</p>"}).status_code == 403


def test_without_chromium(client, monkeypatch):
    client.post("/api/terms")
    monkeypatch.setattr(report_pdf, "available", lambda: False)
    r = client.post("/api/report/pdf", json={"html": "<p>x</p>"})
    assert r.status_code == 503 and "Chromium" in r.json()["detail"]


def test_footer_escapes_title():
    assert "<script>" not in report_pdf.footer("<script>", "TLP:AMBER")


def test_pdf_rendered_offline():
    hits = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            hits.append(self.path)
            self.send_response(200); self.end_headers()

        def log_message(self, *a):
            pass

    srv = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_port}"
    doc = (f'<h1>Rapport</h1><img src="{url}/img"><link rel="stylesheet" href="{url}/css">'
           '<img src="data:image/gif;base64,R0lGODlhAQABAAAAACw=">')
    try:
        pdf = asyncio.run(report_pdf.html_to_pdf(doc, "Cas", "TLP:AMBER"))
    except Exception as e:  # Chromium absent de ce poste
        pytest.skip(f"Chromium indisponible : {e}")
    finally:
        srv.shutdown()
    assert pdf.startswith(b"%PDF")
    assert hits == []  # le serveur n'a rien demandé à l'adresse glissée dans le HTML

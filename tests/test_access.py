"""Mot de passe d'accès facultatif et en-têtes de sécurité (hors ligne)."""
import base64

import pytest
from fastapi.testclient import TestClient

from app.core import config, store


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr("app.core.sessions.DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "pandite.db")
    from app.main import app
    with TestClient(app) as c:
        yield c


def basic(password: str, user: str = "moi") -> dict:
    return {"Authorization": "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()}


def test_no_password_by_default(client):
    assert config.ACCESS_PASSWORD == ""
    assert client.get("/api/terms").status_code == 200


def test_password_required_when_set(client, monkeypatch):
    monkeypatch.setattr(config, "ACCESS_PASSWORD", "s3cret-é")
    r = client.get("/")
    assert r.status_code == 401 and r.headers["www-authenticate"].startswith("Basic")
    assert client.get("/api/terms", headers=basic("faux")).status_code == 401
    assert client.get("/api/terms", headers={"Authorization": "Basic !!pas-du-base64"}).status_code == 401
    assert client.get("/api/terms", headers=basic("s3cret-é")).status_code == 200
    assert client.get("/api/terms", headers=basic("s3cret-é", user="autre")).status_code == 200  # nom libre


def test_security_headers_on_every_response(client):
    for path in ("/", "/api/terms", "/static/style.css", "/mentions-legales"):
        h = client.get(path).headers
        assert h["referrer-policy"] == "no-referrer", path
        assert h["x-content-type-options"] == "nosniff", path
        assert h["x-frame-options"] == "DENY", path

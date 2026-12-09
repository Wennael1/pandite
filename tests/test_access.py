"""Mot de passe d'accès facultatif et en-têtes de sécurité (hors ligne)."""
import base64
import os
import subprocess
import sys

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


@pytest.mark.parametrize(("args", "bind"), [
    (["-m", "uvicorn", "app.main:app", "--host=0.0.0.0", "--lifespan", "off"], None),
    (["-m", "uvicorn", "app.main:app"], "::"),
    (["-m", "app.server", "--host", "0.0.0.0", "--compose"], "192.168.1.20"),
])
def test_non_loopback_startup_rejects_empty_password(args, bind):
    env = {**os.environ, "PANDITE_PASSWORD": "", "UVICORN_HOST": "",
           "PANDITE_BIND": bind or "127.0.0.1"}
    if bind == "::":
        env["UVICORN_HOST"] = bind
    result = subprocess.run([sys.executable, *args], env=env, capture_output=True, text=True, timeout=10)
    assert result.returncode != 0
    assert "PANDITE_PASSWORD est obligatoire" in result.stderr


@pytest.mark.parametrize(("bind", "password"), [("127.0.0.1", ""), ("192.168.1.20", "test-secret")])
def test_compose_allows_local_or_password(monkeypatch, bind, password):
    from app import server

    calls = []
    monkeypatch.setattr(server.uvicorn, "run", lambda *args, **kwargs: calls.append((args, kwargs)))
    monkeypatch.setattr(sys, "argv", ["server", "--host", "0.0.0.0", "--compose"])
    monkeypatch.setattr(server.access, "COMPOSE_LOOPBACK", False)
    monkeypatch.setattr(config, "ACCESS_PASSWORD", password)
    monkeypatch.setenv("PANDITE_BIND", bind)
    server.main()
    assert calls == [(("app.main:app",), {"host": "0.0.0.0", "port": 8765})]

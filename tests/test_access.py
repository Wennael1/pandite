"""Connexion, sessions et contrôle de l'écoute, sans accès réseau."""
import hashlib
import os
import subprocess
import sys
import time

import pytest
from fastapi.testclient import TestClient

from app.core import access, auth, config, store

PASSWORD = "s3cret-é"
NEW_PASSWORD = "autre-secret-long"


@pytest.fixture(autouse=True)
def isolated_access(tmp_path, monkeypatch):
    monkeypatch.setattr("app.core.sessions.DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "pandite.db")
    monkeypatch.setattr(config, "ACCESS_PASSWORD", "")
    monkeypatch.setattr(config, "ALLOW_NO_PASSWORD", False)
    monkeypatch.setattr(access, "COMPOSE_LOOPBACK", False)
    monkeypatch.setattr(config, "TRUSTED_PROXY", "")
    monkeypatch.setattr(config, "COOKIE_SECURE", False)


@pytest.fixture()
def client():
    from app.main import app

    with TestClient(app) as c:
        yield c


@pytest.fixture()
def protected(monkeypatch):
    from app.main import app

    monkeypatch.setattr(config, "ACCESS_PASSWORD", PASSWORD)
    with TestClient(app) as c:
        yield c


def login(client, password=PASSWORD, **kwargs):
    return client.post("/api/connexion", json={"password": password, **kwargs})


def change(client, current=PASSWORD, password=NEW_PASSWORD, confirmation=NEW_PASSWORD):
    return client.put("/api/securite/mot-de-passe",
                      json={"current": current, "password": password, "confirmation": confirmation})


def toggle(client, enabled, current=PASSWORD):
    return client.put("/api/securite/protection", json={"enabled": enabled, "current": current})


def test_no_password_by_default_and_first_setup(client):
    assert client.get("/api/terms").status_code == 200
    assert client.get("/api/connexion").json()["can_create"]
    assert client.get("/connexion").status_code == 200
    assert login(client, "court", confirmation="court").status_code == 422
    assert login(client, NEW_PASSWORD, confirmation="different").status_code == 422
    assert login(client, NEW_PASSWORD, confirmation=NEW_PASSWORD).status_code == 204
    assert client.get("/api/connexion").json()["enabled"]
    assert login(client, NEW_PASSWORD, confirmation=NEW_PASSWORD).status_code == 409


def test_protected_pages_redirect_and_apis_return_json(protected):
    for path in ("/", "/image", "/comptes", "/historique", "/rapport", "/modules", "/docs", "/static/index.html"):
        response = protected.get(path, follow_redirects=False)
        assert response.status_code == 303
        assert response.headers["location"] == "/connexion"
        assert response.headers["cache-control"] == "no-store"
    response = protected.get("/api/terms", auth=("ancien", PASSWORD))
    assert response.status_code == 401
    assert response.json() == {"detail": "Connexion requise."}
    assert "www-authenticate" not in response.headers
    for path in ("/connexion", "/mentions-legales", "/static/style.css", "/static/connexion.js"):
        assert protected.get(path).status_code == 200


def test_login_logout_and_independent_visitor_session(protected):
    assert login(protected, "faux").status_code == 401
    response = login(protected)
    assert response.status_code == 204
    cookie = response.headers["set-cookie"]
    assert all(attr in cookie for attr in ("HttpOnly", "SameSite=strict", "Max-Age=43200"))
    assert "Secure" not in cookie
    token = protected.cookies[auth.COOKIE]
    digest = hashlib.sha256(token.encode()).digest()
    with store._connect() as con:
        stored, expires = con.execute("SELECT token_hash, expires_at FROM access_sessions").fetchone()
        assert stored == digest
        assert expires == pytest.approx(time.time() + auth.SHORT_SESSION, abs=5)
    assert protected.post("/api/terms").status_code == 200
    sid = protected.cookies["pandite_sid"]
    assert protected.post("/api/deconnexion", json={}).status_code == 204
    with TestClient(protected.app) as other:
        other.cookies.set(auth.COOKIE, token)
        assert other.get("/api/terms").status_code == 401
    assert login(protected).status_code == 204
    assert protected.get("/api/terms").json()["accepted"]
    assert protected.cookies["pandite_sid"] == sid


def test_https_remember_cookie_and_server_expiration(protected):
    with TestClient(protected.app, base_url="https://testserver") as client:
        before = time.time()
        response = login(client, remember=True)
        assert response.status_code == 204
        assert "Secure" in response.headers["set-cookie"]
        assert "Max-Age=2592000" in response.headers["set-cookie"]
        with store._connect() as con:
            expires, = con.execute("SELECT expires_at FROM access_sessions").fetchone()
            assert expires == pytest.approx(before + auth.LONG_SESSION, abs=5)
            con.execute("UPDATE access_sessions SET expires_at=?", (before,))
        assert client.get("/api/account").status_code == 401


def test_password_change_keeps_current_browser_and_revokes_others(protected):
    assert login(protected).status_code == 204
    with TestClient(protected.app) as other:
        assert login(other).status_code == 204
        assert change(protected, current="faux").status_code == 401
        assert change(protected, password="court", confirmation="court").status_code == 422
        assert change(protected, confirmation="different").status_code == 422
        assert change(protected).status_code == 204
        assert protected.get("/api/account").status_code == 200
        assert other.get("/api/account").status_code == 401
        assert login(other).status_code == 401
        assert login(other, NEW_PASSWORD).status_code == 204


def test_toggle_requires_password_and_invalidates_sessions(protected):
    assert toggle(protected, False).status_code == 401
    assert login(protected).status_code == 204
    with TestClient(protected.app) as other:
        assert login(other).status_code == 204
        assert toggle(protected, False, "faux").status_code == 401
        assert toggle(protected, False).status_code == 204
        assert other.get("/api/account").status_code == 200
        assert not other.get("/api/connexion").json()["enabled"]
        assert toggle(protected, True, "faux").status_code == 401
        assert toggle(protected, True).status_code == 204
        assert protected.get("/api/account").status_code == 200
        assert other.get("/api/account").status_code == 401


def test_brute_force_blocks_by_ip_with_increasing_delays(protected, monkeypatch):
    now = time.time()
    monkeypatch.setattr(auth, "time", type("Clock", (), {"time": lambda: now}))
    for _ in range(4):
        assert login(protected, "faux").status_code == 401
    blocked = login(protected, "faux")
    assert blocked.status_code == 429
    assert blocked.headers["retry-after"] == "30"
    assert login(protected).status_code == 429
    with TestClient(protected.app, client=("192.0.2.1", 50000)) as other:
        assert login(other).status_code == 204
    now += 31
    assert login(protected, "faux").headers["retry-after"] == "60"
    now += 61
    assert login(protected).status_code == 204
    assert login(protected, "faux").status_code == 401


def test_env_password_migrates_once(protected, monkeypatch):
    assert login(protected).status_code == 204
    with store._connect() as con:
        salt, password_hash = con.execute("SELECT salt, password_hash FROM access_settings").fetchone()
    assert len(salt) == 16
    assert password_hash == hashlib.scrypt(
        PASSWORD.encode(), salt=salt, n=2**15, r=8, p=3, maxmem=64 * 1024**2)
    assert change(protected).status_code == 204
    monkeypatch.setattr(config, "ACCESS_PASSWORD", "different-env")
    with TestClient(protected.app) as restarted:
        assert login(restarted, "different-env").status_code == 401
        assert login(restarted).status_code == 401
        assert login(restarted, NEW_PASSWORD).status_code == 204
    monkeypatch.setattr(config, "ACCESS_PASSWORD", "")
    access.require_password("192.0.2.10")


def test_required_setup_from_loopback_only():
    from app.main import app

    for ip in ("192.0.2.10", "127.0.0.1"):
        with TestClient(app, base_url="http://192.0.2.5", client=(ip, 50000)) as client:
            response = client.get("/", follow_redirects=False)
            assert response.headers["location"] == "/connexion"
            assert client.get("/api/terms").status_code == 401
            local = ip == "127.0.0.1"
            assert client.get("/api/connexion").json()["can_create"] == local
            response = login(client, NEW_PASSWORD, confirmation=NEW_PASSWORD)
            assert response.status_code == (204 if local else 403)


def test_allow_no_password_starts_external_and_can_enable(monkeypatch, caplog):
    from app import server
    from app.main import app

    monkeypatch.setattr(config, "ALLOW_NO_PASSWORD", True)
    calls = []
    monkeypatch.setattr(server.uvicorn, "run", lambda *args, **kwargs: calls.append((args, kwargs)))
    monkeypatch.setattr(sys, "argv", ["server", "--host", "0.0.0.0"])
    server.main()
    assert calls == [(("app.main:app",), {"host": "0.0.0.0", "port": 8765, "proxy_headers": False})]
    assert "sans mot de passe" in caplog.text
    with TestClient(app, base_url="http://192.0.2.5", client=("192.0.2.10", 50000)) as client:
        assert client.get("/api/terms").status_code == 200
        assert not client.get("/api/connexion").json()["enabled"]
        assert login(client, NEW_PASSWORD, confirmation=NEW_PASSWORD).status_code == 204
        client.cookies.clear()
        assert client.get("/api/terms").status_code == 401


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
    env = {**os.environ, "PANDITE_PASSWORD": "", "PANDITE_ALLOW_NO_PASSWORD": "0",
           "PANDITE_DB": str(store.DB_PATH), "UVICORN_HOST": "", "PANDITE_BIND": bind or "127.0.0.1"}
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
    monkeypatch.setattr(config, "ACCESS_PASSWORD", password)
    monkeypatch.setenv("PANDITE_BIND", bind)
    server.main()
    assert calls == [(("app.main:app",), {"host": "0.0.0.0", "port": 8765, "proxy_headers": False})]

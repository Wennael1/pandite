"""HTTPS optionnel derrière un reverse-proxy (docs/HTTPS.md) : IP client, cookies Secure, mot de passe imposé."""
import sys

import pytest
from fastapi.testclient import TestClient
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from app.core import access, auth, config, store

PASSWORD = "s3cret-proxy"
PROXY = "192.0.2.2"
PROXY_NETWORK = "192.0.2.0/28"


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr("app.core.sessions.DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "pandite.db")
    monkeypatch.setattr(config, "ACCESS_PASSWORD", "")
    monkeypatch.setattr(config, "ALLOW_NO_PASSWORD", False)
    monkeypatch.setattr(config, "TRUSTED_PROXY", "")
    monkeypatch.setattr(config, "COOKIE_SECURE", False)
    monkeypatch.setattr(access, "COMPOSE_LOOPBACK", False)


def proxied(trusted: str, client_ip: str):
    """Application enveloppée comme Uvicorn le fait avec forwarded_allow_ips."""
    from app.main import app

    wrapped = ProxyHeadersMiddleware(app, trusted_hosts=trusted) if trusted else app
    return TestClient(wrapped, base_url="http://pandite:8765",
                      client=(client_ip, 40000))


def login(client, password=PASSWORD, **headers):
    return client.post("/api/connexion", json={"password": password}, headers=headers)


def test_server_reads_forwarded_headers_only_from_declared_proxy(monkeypatch):
    from app import server

    calls = []
    monkeypatch.setattr(server.uvicorn, "run", lambda *args, **kwargs: calls.append(kwargs))
    monkeypatch.setattr(sys, "argv", ["server", "--host", "127.0.0.1"])
    server.main()
    monkeypatch.setattr(config, "ACCESS_PASSWORD", PASSWORD)
    monkeypatch.setattr(config, "TRUSTED_PROXY", PROXY_NETWORK)
    server.main()
    assert calls == [{"host": "127.0.0.1", "port": 8765, "proxy_headers": False},
                     {"host": "127.0.0.1", "port": 8765, "forwarded_allow_ips": PROXY_NETWORK}]


@pytest.mark.parametrize("compose", [False, True])
def test_proxy_requires_password_even_on_loopback(monkeypatch, compose):
    monkeypatch.setattr(config, "TRUSTED_PROXY", PROXY)
    with pytest.raises(RuntimeError, match="derrière un reverse-proxy"):
        access.require_password("127.0.0.1", compose=compose)
    assert access.requires_setup(("127.0.0.1", 8765))
    monkeypatch.setattr(access, "COMPOSE_LOOPBACK", True)
    assert access.requires_setup(("0.0.0.0", 8765))
    monkeypatch.setattr(config, "ALLOW_NO_PASSWORD", True)
    access.require_password("127.0.0.1", compose=compose)
    assert not access.requires_setup(("127.0.0.1", 8765))


def test_first_password_not_creatable_through_proxy(monkeypatch):
    monkeypatch.setattr(config, "TRUSTED_PROXY", PROXY)
    with proxied(PROXY, PROXY) as client:
        # même un X-Forwarded-For forgé en 127.0.0.1 passe par le proxy, qui le remplace (Caddy) :
        # ici le proxy transmet l'IP LAN du visiteur
        state = client.get("/api/connexion", headers={"X-Forwarded-For": "192.168.1.50"}).json()
        assert not state["can_create"]
        assert client.get("/api/terms", headers={"X-Forwarded-For": "192.168.1.50"}).status_code == 401


@pytest.mark.parametrize("trusted", [PROXY, PROXY_NETWORK])
def test_forwarded_proto_and_ip_from_trusted_proxy(monkeypatch, trusted):
    monkeypatch.setattr(config, "ACCESS_PASSWORD", PASSWORD)
    monkeypatch.setattr(config, "TRUSTED_PROXY", trusted)
    https = {"X-Forwarded-Proto": "https"}
    with proxied(trusted, PROXY) as client:
        response = login(client, **https, **{"X-Forwarded-For": "192.168.1.50"})
        assert response.status_code == 204
        assert "Secure" in response.headers["set-cookie"]
        # Le navigateur a envoyé le cookie au proxy HTTPS, qui le relaie sur la liaison HTTP.
        headers = {**https, "Cookie": f"{auth.COOKIE}={response.cookies[auth.COOKIE]}"}
        assert "Secure" in client.get("/api/terms", headers=headers).headers["set-cookie"]  # pandite_sid
        # anti-force brute compté par visiteur réel, pas sur l'IP du proxy
        for _ in range(5):
            last = login(client, "faux", **https, **{"X-Forwarded-For": "192.168.1.66"})
        assert last.status_code == 429
        assert login(client, **https, **{"X-Forwarded-For": "192.168.1.50"}).status_code == 204


@pytest.mark.parametrize("trusted", ["", PROXY])
def test_forwarded_headers_ignored_from_other_clients(monkeypatch, trusted):
    monkeypatch.setattr(config, "ACCESS_PASSWORD", PASSWORD)
    monkeypatch.setattr(config, "TRUSTED_PROXY", trusted)
    with proxied(trusted, "192.168.1.66") as client:
        forged = {"X-Forwarded-Proto": "https", "X-Forwarded-For": "192.168.1.99"}
        response = login(client, **forged)
        assert response.status_code == 204
        assert "Secure" not in response.headers["set-cookie"]
        for _ in range(5):
            last = login(client, "faux", **{"X-Forwarded-For": "192.0.2.1"})
        assert last.status_code == 429
        # changer d'X-Forwarded-For ne contourne pas le blocage : l'IP réelle reste 192.168.1.66
        assert login(client, **{"X-Forwarded-For": "192.0.2.2"}).status_code == 429


def test_cookie_secure_forced(monkeypatch):
    monkeypatch.setattr(config, "ACCESS_PASSWORD", PASSWORD)
    monkeypatch.setattr(config, "COOKIE_SECURE", True)
    from app.main import app

    with TestClient(app) as client:
        response = login(client)
        assert response.status_code == 204
        assert "Secure" in response.headers["set-cookie"]
        assert client.get("/api/terms").status_code == 401
        cookies = client.get("/api/terms", headers={
            "Cookie": f"{auth.COOKIE}={response.cookies[auth.COOKIE]}",
        }).headers.get_list("set-cookie")
        assert cookies and all("Secure" in c for c in cookies)

"""Sessions visiteur, « Mes comptes », GHunt sans compte réel."""
import asyncio
import json
import os
import stat
import subprocess

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from app.core import config, ghunt as ghunt_core
from app.core.inputs import parse_input
from app.core.sessions import Session, set_current


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr("app.core.sessions.DATA_DIR", tmp_path)
    from app.main import app
    with TestClient(app) as c:
        yield c


def test_cookie_and_isolated_keys(client):
    r = client.get("/api/account")
    assert "pandite_sid" in r.cookies
    assert r.json()["google"] is None
    assert client.put("/api/account/keys/github", json={"value": "ghp_secret"}).status_code == 200
    acc = client.get("/api/account").json()
    assert next(k for k in acc["keys"] if k["name"] == "github")["set"] is True
    assert "ghp_secret" not in json.dumps(acc)  # jamais réaffichée

    from app.main import app
    with TestClient(app) as other:  # autre navigateur : ne voit pas la clé
        acc2 = other.get("/api/account").json()
        assert next(k for k in acc2["keys"] if k["name"] == "github")["set"] is False

    assert client.put("/api/account/keys/inconnue", json={"value": "x"}).status_code == 404


def test_forged_sid_rejected(client):
    client.cookies.set("pandite_sid", "../../etc")
    r = client.get("/api/account")
    assert r.cookies.get("pandite_sid") and r.cookies["pandite_sid"] != "../../etc"


def test_ghunt_module_without_login():
    from app.modules.ghunt import run
    set_current(Session("a" * 43))
    gmail = asyncio.run(run(parse_input("someone@gmail.com"), None))
    assert gmail[0].exists is None and gmail[0].data["action"] == "login_required"
    assert asyncio.run(run(parse_input("someone@example.com"), None)) == []  # pas de bruit hors Gmail


def _bridge(*args, stdin=""):
    out = subprocess.run([str(config.GHUNT_PYTHON), str(ghunt_core.BRIDGE), *args], input=stdin,
                         capture_output=True, text=True, timeout=120)
    return json.loads(out.stdout.strip().splitlines()[-1])


@pytest.mark.skipif(not ghunt_core.available(), reason="environnement GHunt absent")
def test_bridge_rejects_garbage():
    r = _bridge("login", stdin="pas un jeton")
    assert r["ok"] is False and "oauth2_4" in r["error"]


@pytest.mark.live
@pytest.mark.skipif(not ghunt_core.available(), reason="environnement GHunt absent")
def test_bridge_fake_token_refused_by_google():
    r = _bridge("login", stdin="oauth2_4/faux-jeton-de-test")
    assert r["ok"] is False
    assert "_credentials" not in r


def test_ghunt_found_with_partial_errors(monkeypatch):
    """Compte trouvé mais partie Maps cassée : « trouvé », champs vides retirés, partie en échec signalée."""
    from app.modules import ghunt as mod
    session = Session("b" * 43)
    monkeypatch.setattr(Session, "google", lambda self: {"email": "t@gmail.com", "name": None})
    monkeypatch.setattr(ghunt_core, "available", lambda: True)

    async def fake_email(s, address, timeout=80):
        return ghunt_core.EmailHunt("found", {"gaia_id": "123", "name": "", "user_types": ["GOOGLE_USER"],
                                              "maps_reviews": "https://www.google.com/maps/contrib/123/reviews"},
                                    {"maps": "JSONDecodeError"})
    monkeypatch.setattr(ghunt_core, "email", fake_email)

    async def no_browser(gaia, timeout_ms=30000):  # pas de vrai navigateur dans les tests hors ligne
        return None
    monkeypatch.setattr(mod.maps, "read_reviews", no_browser)
    set_current(session)
    r = asyncio.run(mod.run(parse_input("t@gmail.com"), None))[0]
    assert r.exists is True and r.data["gaia_id"] == "123" and "name" not in r.data
    assert r.url.endswith("/123/reviews") and "Google Maps" in r.error


def test_parse_maps_review_block():
    from app.core.maps import parse_review
    text = ("Musée d'exemple\n1 rue de l'Exemple, 75000 Paris, France\n\ue5d4\n\ue838\nil y a un an\n"
            "Belle visite, à refaire.\nDurée d'attente\n10 à 30 minutes\nJ'aime")
    r = parse_review("Musée d'exemple", "5\xa0étoiles", text)
    assert r == {"place": "Musée d'exemple", "address": "1 rue de l'Exemple, 75000 Paris, France", "stars": 5,
                 "when": "il y a un an", "text": "Belle visite, à refaire."}


def test_ghunt_env_hides_access_password(tmp_path, monkeypatch):
    from app.core.sessions import Session
    monkeypatch.setattr("app.core.sessions.DATA_DIR", tmp_path)
    monkeypatch.setenv("PANDITE_PASSWORD", "secret")
    monkeypatch.setenv("PANDITE_SECRET_KEY", "cle-test")
    env = ghunt_core._env(Session("a" * 43))
    assert "PANDITE_PASSWORD" not in env and env["HOME"]
    assert "PANDITE_SECRET_KEY" not in env


def test_migration_at_startup_encrypts_api_keys_and_ghunt(tmp_path, monkeypatch):
    from app.core import store
    from app.core.sessions import ENCRYPTED
    from app.main import app

    monkeypatch.setattr("app.core.sessions.DATA_DIR", tmp_path)
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "test.db")
    monkeypatch.delenv("PANDITE_SECRET_KEY", raising=False)
    session = Session("m" * 43)
    session.ghunt_creds.parent.mkdir(parents=True)
    session.ghunt_creds.write_text("test-old-ghunt")
    keys_path = session.dir / "keys.json"
    keys_path.write_text('{"github":"test-old-key"}')
    with TestClient(app):
        key_path = tmp_path / "secret.key"
        if os.name == "posix":
            assert stat.S_IMODE(key_path.stat().st_mode) == 0o600
        cipher = Fernet(key_path.read_bytes())
        assert keys_path.read_bytes().startswith(ENCRYPTED)
        assert session.ghunt_creds.read_bytes().startswith(ENCRYPTED)
        assert cipher.decrypt(session.ghunt_creds.read_bytes()[len(ENCRYPTED):]) == b"test-old-ghunt"
        assert session.key("github") == "test-old-key"
    with TestClient(app):
        assert session.load_ghunt_creds() == "test-old-ghunt"


def test_ghunt_credentials_pass_via_pipes_and_are_encrypted(tmp_path, monkeypatch):
    from app.core.sessions import ENCRYPTED

    monkeypatch.setattr("app.core.sessions.DATA_DIR", tmp_path)
    key = Fernet.generate_key()
    cipher = Fernet(key)
    monkeypatch.setenv("PANDITE_SECRET_KEY", key.decode())
    monkeypatch.setattr(ghunt_core, "available", lambda: True)
    session = Session("g" * 43)

    async def run(args, visitor, stdin, timeout):
        assert visitor == session and str(session.ghunt_creds) not in args
        if args[1] == "login":
            assert stdin == b"test-login-token" and not session.ghunt_creds.exists()
            return 0, '{"ok": true, "_credentials": "test-issued-creds"}'
        assert stdin == b"test-issued-creds"
        return 0, '{"status": "not_found", "_credentials": "test-refreshed-creds"}'

    monkeypatch.setattr(ghunt_core, "_run", run)
    assert asyncio.run(ghunt_core.login(session, "test-login-token")) == {"ok": True}
    assert asyncio.run(ghunt_core.email(session, "target@example.com")).status == "not_found"
    assert not (tmp_path / "secret.key").exists()
    assert cipher.decrypt(session.ghunt_creds.read_bytes()[len(ENCRYPTED):]) == b"test-refreshed-creds"

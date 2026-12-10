"""Clés PGP (parseur, keys.openpgp.org) et Keybase : hors ligne (réponses simulées) + tests réels."""
import asyncio
import base64
import hashlib
import struct
from pathlib import Path

import httpx
import pytest

from app.core import pgp, store
from app.core.inputs import parse_input
from app.core.models import InputType
from app.modules import keybase, pgp_keys

FIXTURE = Path(__file__).parent / "fixtures" / "pgp_python_security.asc"
CREATED = 1_600_000_000  # 2020-09-13


# --- construction d'une clé de test (fausse matière RSA, structure OpenPGP valide) ---
def _new_packet(tag: int, body: bytes) -> bytes:
    n = len(body)
    if n < 192:
        length = bytes([n])
    elif n < 8384:
        n2 = n - 192
        length = bytes([(n2 >> 8) + 192, n2 & 0xFF])
    else:
        length = b"\xff" + struct.pack(">I", n)
    return bytes([0xC0 | tag]) + length + body


def _old_packet(tag: int, body: bytes) -> bytes:
    return bytes([0x80 | (tag << 2) | 1]) + struct.pack(">H", len(body)) + body


def _mpi(value: bytes) -> bytes:
    return struct.pack(">H", len(value) * 8) + value


def _key_body(created: int = CREATED, seed: bytes = b"\x01") -> bytes:
    return b"\x04" + struct.pack(">I", created) + b"\x01" + _mpi(b"\xc3" + seed * 127) + _mpi(b"\x01\x00\x01")


def _armor(data: bytes) -> str:
    b64 = base64.b64encode(data).decode()
    lines = [b64[i:i + 64] for i in range(0, len(b64), 64)]
    return ("-----BEGIN PGP PUBLIC KEY BLOCK-----\nComment: test\n\n" + "\n".join(lines)
            + "\n=abcd\n-----END PGP PUBLIC KEY BLOCK-----\n")


def _test_key(uids: list[str], revoked: bool = False, old_format: bool = False) -> tuple[str, str]:
    body = _key_body()
    pkt = _old_packet if old_format else _new_packet
    data = pkt(6, body)
    if revoked:
        data += pkt(2, b"\x04\x20\x01\x08" + b"\x00" * 8)
    for uid in uids:
        data += pkt(13, uid.encode()) + pkt(2, b"\x04\x13\x01\x08" + b"\x00" * 8)
    data += pkt(14, _key_body(seed=b"\x02")) + pkt(2, b"\x04\x18\x01\x08" + b"\x00" * 8)
    fpr = hashlib.sha1(b"\x99" + struct.pack(">H", len(body)) + body).hexdigest().upper()
    return _armor(data), fpr


UIDS = ["Projet Exemple <contact@example.org>", "Projet Exemple (sécurité) <security@example.org>",
        "Example Project <SECURITY@example.org>"]


# --- parseur ---
def test_real_armored_key_python_org():
    [key] = pgp.parse_armored(FIXTURE.read_text())
    # l'empreinte calculée égale celle annoncée par keys.openpgp.org dans l'en-tête « Comment: »
    assert key.fingerprint == "F314452FE3F9BF8704357732D273E0FFD067453C"
    assert key.version == 4 and key.algorithm == "RSA"
    assert key.created.isoformat().startswith("2010-09-08")
    assert key.user_ids == ["Python Security Response Team <security@python.org>"]
    assert key.emails == ["security@python.org"] and key.names == ["Python Security Response Team"]
    assert key.subkeys == 1 and key.revoked is False


@pytest.mark.parametrize("old_format", [False, True])
def test_synthetic_key(old_format):
    armor, fpr = _test_key(UIDS, old_format=old_format)
    [key] = pgp.parse_armored(armor)
    assert key.fingerprint == fpr
    assert key.created.year == 2020
    assert key.emails == ["contact@example.org", "security@example.org"]  # sans doublon, en minuscules
    assert key.names == ["Projet Exemple", "Example Project"]
    assert key.subkeys == 1 and not key.revoked


def test_revocation_detected():
    armor, _ = _test_key(UIDS[:1], revoked=True)
    assert pgp.parse_armored(armor)[0].revoked is True


def test_long_packet_lengths():
    long_uid = "N" * 300 + " <long@example.org>"  # longueur sur 2 octets
    armor, _ = _test_key([long_uid])
    assert pgp.parse_armored(armor)[0].emails == ["long@example.org"]


def test_parse_uid_variants():
    assert pgp.parse_uid("Jean (perso) <J@Ex.org>") == {"name": "Jean", "comment": "perso", "email": "j@ex.org"}
    assert pgp.parse_uid("a@b.org") == {"name": None, "comment": None, "email": "a@b.org"}
    assert pgp.parse_uid("Seulement un nom")["email"] is None


@pytest.mark.parametrize("text", ["pas une clé", "-----BEGIN PGP PUBLIC KEY BLOCK-----\n\n!!!!\n-----END PGP PUBLIC KEY BLOCK-----",
                                  _armor(b"\x99\x00\x10\x04")])
def test_malformed_raises_pgp_error(text):
    with pytest.raises(pgp.PgpError):
        pgp.parse_armored(text)


def test_format_fingerprint():
    assert pgp.format_fingerprint("F314452FE3F9BF87") == "F314 452F E3F9 BF87"


# --- modules, réponses simulées ---
@pytest.fixture()
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "pandite.db")
    store.init()


def kb_user(proofs, username="exampleorg"):
    return {"status": {"code": 0, "name": "OK"}, "them": [{
        "basics": {"username": username, "username_cased": username, "ctime": 1422237461},
        "profile": {"full_name": "Example Org", "bio": "Compte de test", "location": "Paris"},
        "proofs_summary": {"all": proofs},
        "public_keys": {"primary": {"key_fingerprint": "ad4833210ab05db1e7d4a8c4c73f1c17f994ab30"}}}]}


PROOFS = [
    {"proof_type": "twitter", "nametag": "exampleorg", "state": 1, "service_url": "https://twitter.com/exampleorg",
     "proof_url": "https://twitter.com/exampleorg/status/1"},
    {"proof_type": "github", "nametag": "example-gh", "state": 1, "service_url": "https://github.com/example-gh",
     "proof_url": "https://gist.github.com/example-gh/1"},
    {"proof_type": "reddit", "nametag": "revoked_one", "state": 7, "service_url": "https://reddit.com/user/revoked_one"},
    {"proof_type": "hackernews", "nametag": "broken", "state": 3, "service_url": "https://news.ycombinator.com/user?id=broken"},
    {"proof_type": "dns", "nametag": "example.org", "state": 1, "service_url": "dns://example.org"},
    {"proof_type": "mastodon.social", "nametag": "exorg", "state": 1, "service_url": "https://mastodon.social/@exorg"},
]


def _run(mod, value, handler):
    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            return await mod.run(parse_input(value), c)
    return asyncio.run(go())


def test_keybase_proofs_to_pivots(db):
    calls = []

    def handler(req):
        calls.append(req.url)
        assert req.url.params["usernames"] == "exampleorg"
        return httpx.Response(200, json=kb_user(PROOFS))

    main, *linked = _run(keybase, "exampleorg", handler)
    assert main.exists is True and main.url == "https://keybase.io/exampleorg"
    assert main.data["full_name"] == "Example Org" and main.data["location"] == "Paris"
    assert main.data["bio"] == "Compte de test" and main.data["created"] == "2015-01-26"
    assert main.data["web_sites"] == ["example.org"] and main.data["ignored_proofs"] == 2
    pivots = {(p.value, p.domain) for p in main.pivots}
    assert pivots == {("exampleorg", "x.com"), ("example-gh", "github.com"), ("exorg", "mastodon.social")}
    assert all(p.strong and p.type is InputType.USERNAME for p in main.pivots)
    # révoquée / cassée ignorées, DNS sans compte
    assert {r.domain for r in linked} == {"x.com", "github.com", "mastodon.social"}
    gh = next(r for r in linked if r.domain == "github.com")
    assert gh.data["username"] == "example-gh" and gh.data["proof_url"].startswith("https://gist.github.com")
    # 2e appel : cache
    _run(keybase, "exampleorg", handler)
    assert len(calls) == 1


def test_keybase_absent_and_invalid(db):
    [r] = _run(keybase, "zzqxnobody88127", lambda req: httpx.Response(200, json={"status": {"code": 0}, "them": [None]}))
    assert r.exists is False
    [r] = _run(keybase, "jean.dupont", lambda req: pytest.fail("aucune requête pour un pseudo impossible"))
    assert r.exists is False
    [r] = _run(keybase, "someone_x", lambda req: httpx.Response(503))
    assert r.exists is None and "injoignable" in r.error


def test_pgp_keys_found_with_keybase(db):
    armor, fpr = _test_key(UIDS)
    seen = []

    def handler(req):
        seen.append(req.url.host)
        if req.url.host == "keys.openpgp.org":
            assert req.url.raw_path.endswith(b"/by-email/security%40example.org")
            return httpx.Response(200, text=armor)
        assert req.url.params["key_fingerprint"] == fpr.lower()
        payload = kb_user(PROOFS[:3])
        payload["them"][0]["public_keys"]["primary"]["key_fingerprint"] = fpr.lower()
        return httpx.Response(200, json=payload)

    out = _run(pgp_keys, "security@example.org", handler)
    key = out[0]
    assert key.exists is True and key.platform == "Clé PGP vérifiée"
    assert key.data["name"] == "Projet Exemple" and key.data["created"] == "2020-09-13"
    assert key.data["fingerprint"] == pgp.format_fingerprint(fpr)
    assert key.data["other_verified_emails"] == ["contact@example.org"]
    assert [(p.type, p.value, p.strong) for p in key.pivots] == [(InputType.EMAIL, "contact@example.org", True)]
    kb = out[1]
    assert kb.platform == "Keybase" and kb.module == "pgp_keys" and "empreinte" in kb.data["found_by"]
    assert ("exampleorg", "keybase.io") in {(p.value, p.domain) for p in kb.pivots}
    assert {r.domain for r in out[2:]} == {"x.com", "github.com"}  # reddit révoquée ignorée


def test_pgp_keys_quota_and_cache(db):
    armor, _ = _test_key(UIDS)
    hits = []

    def handler(req):
        if req.url.host == "keys.openpgp.org":
            hits.append(1)
            return httpx.Response(200, text=armor)
        return httpx.Response(200, json={"status": {"code": 0}, "them": []})

    assert _run(pgp_keys, "security@example.org", handler)[0].exists is True
    assert _run(pgp_keys, "security@example.org", handler)[0].exists is True  # cache : pas de quota consommé
    [q] = _run(pgp_keys, "other@example.org", handler)  # 2e adresse dans la même minute
    assert q.exists is None and q.status_detail == "quota"
    assert len(hits) == 1


def test_pgp_keys_cache_lasts_7_days(db, monkeypatch):
    captured = {}
    real = store.cache_set

    async def spy(module, key, value, ttl):
        captured[module] = ttl
        await real(module, key, value, ttl)

    monkeypatch.setattr(store, "cache_set", spy)
    _run(pgp_keys, "nobody@example.org", lambda req: httpx.Response(404, text="not found"))
    assert captured["pgp_keys"] == 7 * 24 * 3600


def test_pgp_keys_absent_and_garbage(db, monkeypatch):
    [r] = _run(pgp_keys, "nobody@example.org", lambda req: httpx.Response(404))
    assert r.exists is False
    monkeypatch.setattr(pgp_keys, "QUOTA", ("openpgp_test", 100, 60))
    [r] = _run(pgp_keys, "garbage@example.org", lambda req: httpx.Response(200, text="<html>"))
    assert r.exists is None and "illisible" in r.error


# --- tests réels (cibles d'organisations publiques) ---
def _live(mod, value):
    async def go():
        async with httpx.AsyncClient(follow_redirects=True, timeout=20) as c:
            return await mod.run(parse_input(value), c)
    return asyncio.run(go())


@pytest.mark.live
def test_live_pgp_python_security(db):
    out = _live(pgp_keys, "security@python.org")
    assert out[0].exists is True, out[0].error
    assert out[0].data["name"] == "Python Security Response Team"
    assert out[0].data["fingerprint"].replace(" ", "") == "F314452FE3F9BF8704357732D273E0FFD067453C"


@pytest.mark.live
def test_live_keybase_coinbase(db):
    main, *linked = _live(keybase, "coinbase")
    assert main.exists is True and main.data["full_name"] == "Coinbase"
    assert ("coinbase", "x.com") in {(p.value, p.domain) for p in main.pivots}
    assert main.data["pgp_fingerprints"] == ["AD4833210AB05DB1E7D4A8C4C73F1C17F994AB30"]
    # recherche inverse par empreinte (paramètre key_fingerprint testé le 2026-12-01)
    user = asyncio.run(_lookup_fpr("ad4833210ab05db1e7d4a8c4c73f1c17f994ab30"))
    assert user["basics"]["username"] == "coinbase"


async def _lookup_fpr(fpr):
    async with httpx.AsyncClient(timeout=20) as c:
        return await keybase.lookup(c, key_fingerprint=fpr)


def test_pgp_keys_other_addresses_prefilled(db):
    """L'autre adresse vérifiée (pivot) est servie depuis le cache, sans consommer le quota."""
    armor, _ = _test_key(UIDS)
    hits = []

    def handler(req):
        if req.url.host == "keys.openpgp.org":
            hits.append(1)
            return httpx.Response(200, text=armor)
        return httpx.Response(200, json={"status": {"code": 0}, "them": []})

    _run(pgp_keys, "security@example.org", handler)
    [r] = _run(pgp_keys, "contact@example.org", handler)
    assert r.exists is True and r.data["other_verified_emails"] == ["security@example.org"]
    assert len(hits) == 1

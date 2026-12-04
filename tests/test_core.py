import asyncio

import httpx
import pytest

from app.core.inputs import parse_input
from app.core.models import InputType, Result
from app.core.registry import ModuleSpec
from app.core.runner import run_all


# --- détection des entrées ---

@pytest.mark.parametrize("raw,kind,value", [
    ("Foo.Bar@Example.com", InputType.EMAIL, "foo.bar@example.com"),
    ("06 12 34 56 78", InputType.PHONE, "+33612345678"),
    ("+44 20 7946 0958", InputType.PHONE, "+442079460958"),
    ("john_doe", InputType.USERNAME, "john_doe"),
    ("8.8.8.8", InputType.IP, "8.8.8.8"),
    ("2001:DB8::0:1", InputType.IP, "2001:db8::1"),
    ("https://WWW.Example.com/a?b=c", InputType.DOMAIN, "example.com"),  # www. retiré : on vise le domaine racine
    ("Jean  Dupont", InputType.NAME, "Jean Dupont"),
    ("Anne-Sophie D'Arcy", InputType.NAME, "Anne-Sophie D'Arcy"),
    # régressions signalées le 2026-11-30
    ("@johndoe", InputType.USERNAME, "johndoe"),
    ("https://github.com/johndoe", InputType.USERNAME, "johndoe"),
    ("x.com/johndoe", InputType.USERNAME, "johndoe"),
    ("https://www.linkedin.com/in/jean-dupont-123/", InputType.USERNAME, "jean-dupont-123"),
    ("https://www.youtube.com/@NASA", InputType.USERNAME, "NASA"),
    ("https://www.python.org/about/", InputType.DOMAIN, "python.org"),
    ("example.com", InputType.DOMAIN, "example.com"),
    ("google.fr", InputType.DOMAIN, "google.fr"),
    ("jean.dupont", InputType.USERNAME, "jean.dupont"),  # .dupont est une extension de marque : pas devinée
    ("123456", InputType.USERNAME, "123456"),  # numéro invalide -> repli pseudo
])
def test_parse_detects_type(raw, kind, value):
    q = parse_input(raw)
    assert q.type is kind and q.value == value


@pytest.mark.parametrize("raw,name,keyword", [
    ("Jean Dupont 1990", "Jean Dupont", "1990"),
    ("Jean Dupont, Lyon", "Jean Dupont", "Lyon"),
    ("Jean Dupont", "Jean Dupont", None),
])
def test_name_keyword(raw, name, keyword):
    q = parse_input(raw)
    assert (q.type, q.value, q.keyword) == (InputType.NAME, name, keyword)


def test_phone_parts():
    q = parse_input("0612345678")
    assert (q.phone_country_code, q.phone_national) == (33, "612345678")


def test_forced_username_digits():
    assert parse_input("123456", forced=InputType.USERNAME).type is InputType.USERNAME


def test_forced_domain():
    q = parse_input("Example.COM.", forced=InputType.DOMAIN)
    assert (q.type, q.value, q.domain) == (InputType.DOMAIN, "example.com", "example.com")
    assert parse_input("1.1.1.1", forced=InputType.DOMAIN).type is InputType.IP


@pytest.mark.parametrize("raw,forced", [
    ("pas_un_domaine", InputType.DOMAIN),
    ("1.2.3", InputType.IP),
    ("R2 D2", InputType.NAME),  # aucun mot en lettres pures
])
def test_invalid_forced(raw, forced):
    with pytest.raises(ValueError):
        parse_input(raw, forced)


def test_forced_single_name():
    # type « Nom » choisi explicitement : un nom ou prénom seul est accepté (détection auto non)
    q = parse_input("Linus", forced=InputType.NAME)
    assert (q.type, q.value) == (InputType.NAME, "Linus")
    assert parse_input("Linus").type is InputType.USERNAME  # sans forçage : reste un pseudo


@pytest.mark.parametrize("raw", ["", "a@b", "pseudo!", "+33 1"])
def test_invalid_inputs(raw):
    with pytest.raises(ValueError):
        parse_input(raw)


# --- exécution parallèle ---

def _spec(name, func, timeout=1.0):
    return ModuleSpec(name=name, inputs=frozenset({InputType.USERNAME}), func=func, timeout=timeout)


async def _ok(q, c):
    return [Result(module="ok", platform="ok", exists=True)]


async def _slow(q, c):
    await asyncio.sleep(5)
    return []


async def _boom(q, c):
    raise RuntimeError("cassé")


def test_runner_isolates_timeout_and_errors():
    q = parse_input("john_doe")

    async def go():
        async with httpx.AsyncClient() as client:
            loop = asyncio.get_running_loop()
            t0 = loop.time()
            res = await run_all(q, [_spec("ok", _ok), _spec("slow", _slow, 0.3), _spec("boom", _boom)], client)
            return res, loop.time() - t0

    res, elapsed = asyncio.run(go())
    by = {r.module if r.module != "ok" else "ok": r for r in res}
    assert by["ok"].exists is True
    assert by["slow"].exists is None and "timeout" in by["slow"].error
    assert by["boom"].exists is None and "cassé" in by["boom"].error
    assert elapsed < 1.5  # parallèle, coupé au timeout


def test_detect_endpoint():
    from fastapi.testclient import TestClient

    from app.main import app
    with TestClient(app) as c:
        assert c.get("/api/detect", params={"q": "@johndoe"}).json()["type"] == "username"
        d = c.get("/api/detect", params={"q": "Jean Dupont 1990"}).json()
        assert (d["type"], d["value"], d["keyword"]) == ("name", "Jean Dupont", "1990")
        assert c.get("/api/detect", params={"q": "john.dev", "type": "username"}).json()["type"] == "username"
        assert c.get("/api/detect", params={"q": "pseudo!"}).json()["type"] is None

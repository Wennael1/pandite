"""Module Maigret : fonctions pures hors ligne, et un banc réel marqué live."""
import asyncio
import random
import string
from types import SimpleNamespace

import pytest

from app.core import investigation as inv
from app.core.inputs import parse_input
from app.core.models import InputType, Pivot, Query, Result
from app.core.registry import ModuleSpec
from app.modules import maigret_mod as mm

pytestmark = pytest.mark.skipif(mm._maigret_pkg is None, reason="maigret non installé")


def check(status, url="", ids=None):
    return SimpleNamespace(status=status, site_url_user=url, ids_data=ids, tags=[])


def test_url_has_username_path_or_host_only():
    assert mm.url_has_username("https://github.com/Python", "python")
    assert mm.url_has_username("https://python.itch.io/", "python")
    assert mm.url_has_username("https://x.org/u/j%C3%A9r%C3%B4me", "jérôme")
    # page de recherche : le pseudo n'est que dans la requête
    assert not mm.url_has_username("https://op.gg/lol/summoners/search?q=python&region=kr", "python")
    assert not mm.url_has_username("https://site.com/user/12345", "python")
    assert not mm.url_has_username(None, "python")


def test_profile_data_normalises_fields():
    data = mm.profile_data({"name": " Python Org ", "about": "lang", "avatar": "https://i/a.png",
                            "country": "NL", "username": "PythonOrg", "uid": "1"},
                           ["https://python.org", "pas un lien", "https://python.org"])
    assert data == {"fullname": "Python Org", "bio": "lang", "image": "https://i/a.png", "location": "NL",
                    "site_username": "PythonOrg", "links": ["https://python.org"]}
    assert mm.profile_data(None, None) == {}
    # repr de dict et avatar générique ignorés ; image relative au protocole complétée
    assert mm.profile_data({"location": "{'city': None}", "image": "https://pastebin.com/img/guest.png"}, []) == {}
    assert mm.profile_data({"avatar": "https://simg.duolingo.com/avatar/default_2", "image": "//h.org/a.png"},
                           None) == {"image": "https://h.org/a.png"}


def test_cached_results_apply_current_exclusions(tmp_path, monkeypatch):
    monkeypatch.setattr(mm.store, "DB_PATH", tmp_path / "cache.db")
    mm.store.init()
    query = parse_input("pseudo_fictif", InputType.USERNAME)
    batch = [
        Result(module="maigret", platform="RubyGems", exists=True),
        Result(module="maigret", platform="Exemple", exists=True),
        Result(module="maigret", platform="Bilan", exists=True, category="info",
               data={"claimed": 2, "rejected": 0}),
    ]

    def no_network(*args, **kwargs):
        pytest.fail("Le lot en cache doit être relu sans lancer de recherche.")

    monkeypatch.setattr(mm, "select_sites", no_network)
    asyncio.run(mm.store.cache_set("maigret", f"pivots:{mm.TOP}:{query.value}",
                                    [r.model_dump(mode="json") for r in batch], 60))
    results = asyncio.run(mm.scan(query, "maigret", mm.TOP, deadline=1))
    assert [r.platform for r in results] == ["Exemple", "Bilan"]
    assert results[-1].data == {"claimed": 1, "rejected": 1}


def test_to_results_filters_and_summarises():
    S = mm.MaigretCheckStatus
    raw = {
        "GitHub": {"status": check(S.CLAIMED, ids={"fullname": "Python"}), "url_user": "https://github.com/python",
                   "ids_links": ["https://www.python.org"], "site": SimpleNamespace(tags=["coding"], url_main="")},
        "OP.GG": {"status": check(S.CLAIMED), "url_user": "https://op.gg/search?q=python"},
        "Fredmiranda": {"status": check(S.CLAIMED), "url_user": "https://fredmiranda.com/python"},
        "Reddit": {"status": check(S.AVAILABLE)},
        "Imgur": {"status": check(S.UNKNOWN)},
    }
    out = mm.to_results(raw, "python", "maigret", total=6, elapsed=12.34)
    cards = [r for r in out if r.category != "info"]
    assert [c.platform for c in cards] == ["GitHub"]
    gh = cards[0]
    assert gh.exists and gh.domain == "github.com" and gh.data["username"] == "python"
    assert gh.data["fullname"] == "Python" and gh.data["links"] == ["https://www.python.org"]
    summary = out[-1]
    assert summary.category == "info"
    assert summary.data["claimed"] == 1 and summary.data["rejected"] == 2
    assert summary.data["available"] == 1 and summary.data["unknown"] == 2  # Imgur + 1 site non terminé
    assert summary.data["rejected_sites"] == ["Fredmiranda", "OP.GG"]


def test_blacklist_excluded_from_sites():
    sites = mm.select_sites(400)
    assert not mm.BLACKLIST & set(sites)
    assert len(mm.select_sites(mm.TOP)) >= mm.TOP - len(mm.BLACKLIST)
    assert mm.database() is mm.database()  # chargée une seule fois


def test_extracted_profile_pivots_in_investigation(monkeypatch):
    S = mm.MaigretCheckStatus

    def profile(name, user, links, **ids):
        return {"status": check(S.CLAIMED, f"https://{name}/{user}", ids),
                "ids_usernames": {"alias_extrait": "username", "1035577": "steam_id"},
                "ids_links": links}

    links = [f"https://github.com/{u}" for u in
             ["ancre-exemple", "DOUBLON", "lien-alpha/?utm_source=test", "lien-beta", "lien-gamma", "lien-delta"]]
    verified = profile("github.com", "ancre-exemple", links,
                       email="pivot@example.org", user_id=1234, bio="AKA autre_alias")
    unverified = profile("gitlab.com", "cible_exemple", ["https://github.com/lien-incertain"],
                         social_links="{'twitter': 'https://x.com/alias_public'}",
                         emails="['second@example.org']", previous_usernames="ancien_alias, alias_extrait")
    calls = []

    async def lookup(query, client):
        calls.append(query.value)
        if query.value == "ancre-exemple":
            return mm.to_results({"GitHub": verified}, query.value, "maigret", 1, 0)
        if query.value == "cible_exemple":
            return mm.to_results({"GitLab": unverified}, query.value, "maigret", 1, 0) + [
                Result(module="maigret", platform="Source de test", exists=True, pivots=[
                    Pivot(type=InputType.USERNAME, value="ancre-exemple", source="test", domain="github.com"),
                    Pivot(type=InputType.USERNAME, value="doublon", source="test"),
                ]),
            ]
        return []

    spec = ModuleSpec("maigret", frozenset({InputType.USERNAME}), lookup)
    monkeypatch.setattr(inv, "modules_for", lambda kind, only: [spec] if kind is InputType.USERNAME else [])

    async def run():
        return [event async for event in inv.investigate(parse_input("cible_exemple"), [spec], None)]

    final = asyncio.run(run())[-1].payload
    assert [p["value"] for p in final["pivots"]] == ["ancre-exemple", "doublon", "lien-alpha", "lien-beta"]
    assert all(p["strong"] for p in final["pivots"])
    assert set(calls) == {"cible_exemple", "ancre-exemple", "doublon", "lien-alpha", "lien-beta"}
    proposals = final["proposed_pivots"]
    assert {p["value"] for p in proposals} == {
        "lien-gamma", "lien-delta", "lien-incertain", "alias_extrait", "autre_alias",
        "pivot@example.org", "second@example.org", "alias_public", "ancien_alias",
    }
    assert all(not p["strong"] for p in proposals)
    assert len(proposals) == len({p["value"] for p in proposals})
    # les identifiants internes ne se recherchent pas : jamais proposés comme pivots
    assert not [p for p in proposals if p["type"] == "id"]


def test_missing_library_gives_clear_error(monkeypatch):
    monkeypatch.setattr(mm, "_maigret_pkg", None)
    q = Query(raw="python", type=InputType.USERNAME, value="python")
    out = asyncio.run(mm.scan(q, "maigret", mm.TOP, deadline=5))
    assert len(out) == 1 and out[0].exists is None and "maigret non installé" in out[0].error


def _no_cache(monkeypatch):
    async def get(*a):
        return None

    async def put(*a):
        return None
    monkeypatch.setattr(mm.store, "cache_get", get)
    monkeypatch.setattr(mm.store, "cache_set", put)


@pytest.mark.live
def test_live_random_username_has_no_claimed(monkeypatch):
    _no_cache(monkeypatch)
    name = "".join(random.choices(string.ascii_lowercase + string.digits, k=14))
    q = Query(raw=name, type=InputType.USERNAME, value=name)
    out = asyncio.run(mm.scan(q, "maigret", mm.TOP, deadline=50))
    assert [r.platform for r in out if r.category != "info"] == []


@pytest.mark.live
def test_live_public_org_username(monkeypatch):
    _no_cache(monkeypatch)
    q = Query(raw="python", type=InputType.USERNAME, value="python")
    out = asyncio.run(mm.scan(q, "maigret", mm.TOP, deadline=50))
    cards = [r for r in out if r.category != "info"]
    assert len(cards) >= 10
    assert all("python" in r.url.lower() for r in cards)
    assert any(r.data.get("fullname") or r.data.get("image") for r in cards)

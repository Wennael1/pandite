"""Relevé des observations et comparaison de deux recherches (app/core/observations.py), hors ligne."""
from app.core.models import Result
from app.core.observations import compare, data_digest, observation_key, observe


def acc(**kw):
    base = {"module": "wmn", "platform": "Exemple", "exists": True, "category": "account",
            "url": "https://www.exemple.test/@Fictif_42"}
    return Result(**{**base, **kw})


def test_observation_key_is_stable_and_ignores_ids():
    a = acc(data={"_id": "run1-1"})
    b = acc(module="maigret", data={"_id": "run2-9"})
    assert observation_key(a) == observation_key(b) == "account|exemple.test|fictif_42"
    assert observation_key(acc(data={"username": "@Autre"})) == "account|exemple.test|autre"
    assert observation_key(acc(url=None, domain=None, platform="Site")) == "account|site|"
    info = Result(module="dns_mx · MX", platform="MX", exists=True, category="info")
    assert observation_key(info) == "info|dns_mx|mx"


def test_data_digest_ignores_internal_fields_and_order():
    assert data_digest({"a": 1, "b": 2, "_id": "x"}) == data_digest({"b": 2, "a": 1})
    assert data_digest({"a": 1}) != data_digest({"a": 2})


def test_observe_merges_modules_and_keeps_best_verdict():
    rows = observe([
        acc(module="wmn", confirmation="possible", data={"display_name": "Nom Fictif"}),
        acc(module="maigret"),
        acc(platform="Autre", url="https://autre.test/fictif_42", exists=None, status_detail="blocked"),
        acc(platform="Autre", url="https://autre.test/fictif_42", exists=False, module="maigret"),
        Result(module="name_links", platform="Lien", exists=True, category="link"),
    ])
    by = {o["key"]: o for o in rows}
    assert len(rows) == 2
    found = by["account|exemple.test|fictif_42"]
    assert found["module"] == "maigret, wmn" and found["name"] == "Nom Fictif" and len(found["data_sha256"]) == 64
    assert by["account|autre.test|fictif_42"]["exists"] is False


def test_observe_records_cause_of_unknown():
    [row] = observe([acc(exists=None, status_detail="quota")])
    assert row["cause"] == "quota" and "url" not in row


def test_compare_separates_every_case():
    old = [
        {"key": "a", "platform": "A", "exists": True, "url": "u"},
        {"key": "b", "platform": "B", "exists": True, "url": "u"},
        {"key": "c", "platform": "C", "exists": True, "url": "u"},
        {"key": "d", "platform": "D", "exists": True, "url": "u", "confirmation": "possible"},
        {"key": "e", "platform": "E", "exists": True, "url": "u"},
        {"key": "f", "platform": "F", "exists": False},
    ]
    new = [
        {"key": "a", "platform": "A", "exists": False},
        {"key": "b", "platform": "B", "exists": None, "cause": "blocked"},
        {"key": "d", "platform": "D", "exists": True, "url": "u", "confirmation": "confirmé"},
        {"key": "e", "platform": "E", "exists": True, "url": "u"},
        {"key": "f", "platform": "F", "exists": True, "url": "v"},
        {"key": "g", "platform": "G", "exists": True, "url": "w"},
    ]
    out = compare(old, new)
    assert [o["key"] for o in out["appeared"]] == ["f", "g"]
    assert [o["key"] for o in out["disappeared"]] == ["a"]
    assert out["unreachable"][0]["key"] == "b" and out["unreachable"][0]["cause"] == "blocked"
    assert [o["key"] for o in out["not_rerun"]] == ["c"]
    assert out["changed"][0]["changes"] == [{"field": "niveau", "before": "possible", "after": "confirmé"}]
    assert out["unchanged"] == 1


def test_stable_ids_distinguish_rename_reassignment_and_outage():
    def profile(host, user, platform, module, **ids):
        return acc(domain=host, url=f"https://{host}/{user}", platform=platform, module=module, data={"username": user, **ids})

    before = observe([
        profile("bsky.app", "ancien_fictif", "Bluesky", "bluesky", did="did:plc:fiction1"),
        profile("github.com", "alias_fictif", "GitHub", "wmn"),
        profile("github.com", "alias_fictif", "GitHub", "maigret", github_id=987),
        profile("gitlab.com", "indisponible_fictif", "GitLab", "gitlab", user_id=13),
        profile("twitch.tv", "quota_fictif", "Twitch", "twitch_ivr", twitch_id="999"),
        profile("mastodon.exemple.invalid", "alias_fictif", "Mastodon A", "mastodon", user_id=42),
    ])
    after = observe([
        profile("bsky.app", "nouveau_fictif", "Bluesky", "bluesky", did="did:plc:fiction1"),
        profile("github.com", "alias_fictif", "GitHub", "github_email", github_id=654),
        acc(platform="GitLab", url="https://gitlab.com/indisponible_fictif", module="gitlab", exists=None,
            status_detail="blocked"),
        acc(platform="twitch_ivr", category="info", url=None, module="twitch_ivr", exists=None, status_detail="quota"),
        profile("autre.exemple.invalid", "nouveau_fictif", "Mastodon B", "mastodon", user_id=42),
    ])
    out = compare(before, after)
    assert [(o["platform"], o["changes"][0]["before"], o["changes"][0]["after"]) for o in out["renamed"]] == [
        ("Bluesky", "ancien_fictif", "nouveau_fictif")]
    assert [(o["platform"], o["stable_id"]) for o in out["reassigned"]] == [("GitHub", "654")]
    assert [(o["platform"], o["cause"]) for o in out["unreachable"]] == [("GitLab", "blocked"), ("Twitch", "quota")]
    assert [o["platform"] for o in out["appeared"]] == ["Mastodon B"]
    assert [o["platform"] for o in out["not_rerun"]] == ["Mastodon A"]
    assert out["disappeared"] == out["changed"] == []


def test_legacy_or_conflicting_id_does_not_infer_reassignment():
    older = acc(data={"user_id": 12})
    conflicting = observe([older, acc(module="fake", data={"user_id": 13})])
    new = observe([acc(data={"user_id": 14})])
    assert compare(conflicting, new)["reassigned"] == []
    assert compare(observe([acc()]), new)["reassigned"] == []


def test_compare_route_orders_searches_and_stays_per_visitor(tmp_path, monkeypatch):
    import asyncio
    import time

    from fastapi.testclient import TestClient

    from app.core import store

    monkeypatch.setattr("app.core.sessions.DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "pandite.db")
    from app.main import app
    with TestClient(app) as client:
        client.post("/api/terms")
        sid = client.cookies.get("pandite_sid")
        now = time.time()
        before = [{"key": "a", "platform": "A", "exists": True, "url": "u"}]
        after = [{"key": "a", "platform": "A", "exists": False}, {"key": "b", "platform": "B", "exists": True}]
        old = asyncio.run(store.history_add(sid, "fictif", "username", now - 60, 1.0, {}, [], before))
        new = asyncio.run(store.history_add(sid, "fictif", "username", now, 1.0, {}, [], after))
        foreign = asyncio.run(store.history_add("y" * 43, "fictif", "username", now, 1.0, {}, [], after))
        r = client.get(f"/api/history/compare?old={new}&new={old}")  # ordre rétabli par la date
        body = r.json()
        assert r.status_code == 200 and body["old"]["id"] == old and body["new"]["id"] == new
        assert [o["key"] for o in body["disappeared"]] == ["a"] and [o["key"] for o in body["appeared"]] == ["b"]
        assert client.get(f"/api/history/compare?old={old}&new={foreign}").status_code == 404

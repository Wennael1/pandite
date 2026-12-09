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

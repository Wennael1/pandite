"""XposedOrNot (breach-analytics) et catalogue HIBP : réponses simulées hors ligne + un test réel marqué live."""
import asyncio
import json

import httpx
import pytest

from app.core import breach_catalog, store
from app.core.inputs import parse_input
from app.modules import xposedornot

# forme réelle de breach-analytics (relevée le 2026-12-01 sur test@example.com), réduite
ANALYTICS = {
    "BreachMetrics": {
        "passwords_strength": [{"EasyToCrack": 1, "PlainText": 1, "StrongHash": 0, "Unknown": 0}],
        "risk": [{"risk_label": "High", "risk_score": 80}],
        "yearwise_details": [{"y2012": 0, "y2013": 1, "y2019": 1, "y2020": 2}],
        "industry": [[["info", 2]]],
    },
    "BreachesSummary": {"site": "Adobe;Collection1;Zoosk;SpamCorp;Dropbox"},
    "ExposedBreaches": {"breaches_details": [
        {"breach": "Adobe", "domain": "adobe.com", "industry": "Information Technology", "xposed_date": "2013",
         "xposed_data": "Email addresses;Password hints;Passwords;Usernames", "password_risk": "hardtocrack"},
        {"breach": "Collection1", "domain": "", "industry": "Misc", "xposed_date": "2019",
         "xposed_data": "Email addresses;Passwords"},
        {"breach": "Zoosk", "domain": "zoosk.com", "industry": "Entertainment", "xposed_date": "2020",
         "xposed_data": "Email addresses;Dates of birth;Password hashes"},
        {"breach": "SpamCorpList", "domain": "data4marketers.com", "industry": "Marketing", "xposed_date": "2020",
         "xposed_data": "Email addresses;Names;Phone numbers"},
        {"breach": "Dropbox", "domain": "www.dropbox.com", "industry": "Information Technology", "xposed_date": "2012",
         "xposed_data": "Email addresses;Passwords;Security questions and answers"},
    ]},
    "PastesSummary": {"cnt": 0, "domain": "", "tmpstmp": ""},
}
HIBP = [
    {"Name": "Adobe", "Domain": "adobe.com", "BreachDate": "2013-10-04", "IsFabricated": False, "IsSpamList": False,
     "DataClasses": ["Passwords"], "Description": "..."},
    {"Name": "Zoosk", "Domain": "zoosk.com", "BreachDate": "2011-01-01", "IsFabricated": True, "IsSpamList": False},
    {"Name": "Zoosk2020", "Domain": "zoosk.com", "BreachDate": "2020-01-12", "IsFabricated": False, "IsSpamList": False},
    {"Name": "SCDailyPhoneSpamList", "Domain": "data4marketers.com", "IsFabricated": False, "IsSpamList": True},
    {"Name": "SpecialKSpamList", "Domain": "data4marketers.com", "IsFabricated": False, "IsSpamList": True},
    {"Name": "LinkedIn", "Domain": "linkedin.com", "IsFabricated": False, "IsSpamList": False},
    {"Name": "LinkedInScrape2023", "Domain": "linkedin.com", "IsFabricated": False, "IsSpamList": True},
]


@pytest.fixture(autouse=True)
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "pandite.db")


def _client(handler):
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def _handler(analytics=ANALYTICS, hibp=HIBP, calls=None):
    def handler(req):
        if calls is not None:
            calls.append(str(req.url))
        if req.url.host == "haveibeenpwned.com":
            assert req.headers.get("user-agent")  # HIBP refuse les requêtes sans User-Agent
            return httpx.Response(200, json=hibp) if hibp is not None else httpx.Response(503)
        assert req.url.path == "/v1/breach-analytics"
        return analytics(req) if callable(analytics) else httpx.Response(200, json=analytics)
    return handler


def _run(handler, email="jd@example.com"):
    async def go():
        async with _client(handler) as c:
            return await xposedornot.run(parse_input(email), c)
    return asyncio.run(go())


def test_analytics_categories_timeline_sectors_without_passwords():
    calls = []
    rs = _run(_handler(calls=calls))
    assert any("email=jd%40example.com" in u or "email=jd@example.com" in u for u in calls)
    info = rs[0]
    assert info.category == "info" and info.exists is True and info.data["count"] == 5
    assert info.data["exposed_categories"] == ["Dates of birth", "Email addresses", "Names", "Phone numbers", "Usernames"]
    assert info.data["timeline"] == {"2013": 1, "2019": 1, "2020": 2}
    assert info.data["sectors"]["Information Technology"] == 2
    assert "Adobe (2013)" in info.data["breaches"] and "Collection1 (2019)" in info.data["breaches"]
    dumped = json.dumps([r.model_dump() for r in rs]).lower()
    for word in ("password", "hash", "plaintext", "easytocrack", "security question", "hardtocrack"):
        assert word not in dumped, word


def test_fabricated_spam_and_compilations_create_no_account():
    rs = _run(_handler())
    accounts = rs[1:]
    # Collection1 (sans site), Zoosk (fabriquée), SpamCorpList (domaine 100 % spam) écartées
    assert sorted(r.domain for r in accounts) == ["adobe.com", "dropbox.com"]
    assert all(r.category == "account" and r.data["breach_only"] is True for r in accounts)
    ignored = " ".join(rs[0].data["ignored_as_accounts"])
    assert "Zoosk : fuite fabriquée" in ignored and "SpamCorpList : liste de spam" in ignored
    assert rs[0].data["catalog"] == "HIBP"


def test_catalog_down_keeps_accounts_and_says_so():
    rs = _run(_handler(hibp=None))
    assert sorted(r.domain for r in rs[1:]) == ["adobe.com", "data4marketers.com", "dropbox.com", "zoosk.com"]
    assert rs[0].data["catalog"].startswith("indisponible")


def test_not_found_and_null_payload():
    assert _run(_handler(analytics=lambda r: httpx.Response(404, json={"Error": "Not found"})))[0].exists is False
    null = {"BreachMetrics": None, "ExposedBreaches": None, "PastesSummary": {"cnt": 0}}
    rs = _run(_handler(analytics=null), email="nobody2@example.com")
    assert len(rs) == 1 and rs[0].exists is False and rs[0].category == "info"


def test_429_is_quota_not_cached():
    rs = _run(_handler(analytics=lambda r: httpx.Response(429, text="Too Many Requests")))
    assert rs[0].exists is None and rs[0].status_detail == "quota" and "quota" in rs[0].error
    # pas de cache sur erreur : la recherche suivante interroge de nouveau
    assert _run(_handler())[0].exists is True


def test_hourly_and_daily_quotas(monkeypatch):
    taken = []

    async def fake_quota(name, limit, per):
        taken.append((name, limit, per))
        return name != "xposedornot_h"
    monkeypatch.setattr(store, "take_quota", fake_quota)
    calls = []
    rs = _run(_handler(calls=calls))
    assert ("xposedornot_h", 25, 3600) in taken
    assert rs[0].status_detail == "quota" and "quota" in rs[0].error
    assert not any("xposedornot" in u for u in calls)  # aucune requête envoyée hors quota

    taken.clear()

    async def day_out(name, limit, per):
        taken.append((name, limit, per))
        return name != "xposedornot_d"
    monkeypatch.setattr(store, "take_quota", day_out)
    assert _run(_handler(), email="other@example.com")[0].status_detail == "quota"
    assert ("xposedornot_d", 100, 86400) in taken


def test_real_quota_counter_blocks_26th_request():
    async def go():
        ok = [await store.take_quota("xposedornot_h", 25, 3600) for _ in range(26)]
        return ok
    ok = asyncio.run(go())
    assert ok[:25] == [True] * 25 and ok[25] is False


def test_response_is_cached():
    calls = []
    _run(_handler(calls=calls))
    _run(_handler(calls=calls))
    assert sum("breach-analytics" in u for u in calls) == 1
    assert sum("haveibeenpwned" in u for u in calls) == 1  # catalogue en cache aussi


def test_catalog_lookup_rules():
    cat = breach_catalog.compact(HIBP)
    assert "DataClasses" not in json.dumps(cat) and "Description" not in json.dumps(cat)
    assert breach_catalog.is_noise(breach_catalog.lookup(cat, "zoosk")) == "fuite fabriquée (HIBP)"
    assert breach_catalog.is_noise(breach_catalog.lookup(cat, "Zoosk 2020", "zoosk.com")) is None
    # domaine mixte (vraie fuite + scrape spam) : pas de conclusion par domaine
    assert breach_catalog.lookup(cat, "UnknownLinkedInDump", "linkedin.com") is None
    assert breach_catalog.is_noise(breach_catalog.lookup(cat, "LinkedIn Scrape 2023")) == "liste de spam (HIBP)"
    assert breach_catalog.is_noise(breach_catalog.lookup(cat, "Whatever", "https://www.data4marketers.com/")) \
        == "liste de spam (HIBP)"
    assert breach_catalog.lookup(None, "Adobe") is None


@pytest.mark.live
def test_live_example_address():
    """Adresse d'exemple publique uniquement (consomme 1 requête du quota horaire)."""
    async def go():
        async with httpx.AsyncClient() as c:
            return await xposedornot.run(parse_input("test@example.com"), c)
    rs = asyncio.run(go())
    info = rs[0]
    assert info.exists is True and info.data["count"] > 10
    assert info.data["exposed_categories"] and info.data["timeline"]
    assert "password" not in json.dumps([r.model_dump() for r in rs]).lower()

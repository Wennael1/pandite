"""urlscan.io (recherche seule) : réponses simulées + test réel."""
import asyncio

import httpx
import pytest

from app.core import store
from app.core.inputs import parse_input
from app.core.models import InputType
from app.modules.urlscan import run

D = "exemple-invente.fr"
FOUND = {"total": 2, "has_more": False, "search_date_limit_days": 30, "results": [
    {"_id": "aaaa-1", "task": {"time": "2026-12-01T10:00:00.000Z", "url": f"http://{D}/", "tags": ["phishing"]},
     "page": {"url": f"https://{D}/", "title": "Accueil", "ip": "9.9.9.1", "asn": "AS64999", "server": "nginx",
              "domain": D}},
    {"_id": "aaaa-2", "task": {"time": "2026-11-20T10:00:00.000Z", "url": f"https://{D}/a"},
     "page": {"url": f"https://{D}/a", "ip": "9.9.9.2", "domain": D}},
]}


@pytest.fixture(autouse=True)
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "pandite.db")
    store.init()


def _run(raw, handler, forced=InputType.DOMAIN):
    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            return await run(parse_input(raw, forced), c)
    return asyncio.run(go())[0]


def test_search_only_never_scan():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json=FOUND)
    r = _run(D, handler)
    assert [(q.method, q.url.path) for q in seen] == [("GET", "/api/v1/search/")]
    assert seen[0].url.params["q"] == f'page.domain:"{D}"'
    assert r.exists is True and r.category == "info"
    assert r.data["analyses"] == 2 and r.data["ip_vues"] == ["9.9.9.1", "9.9.9.2"]
    assert r.data["dernieres"][0] == f"2026-12-01 · https://{D}/ · Accueil · 9.9.9.1 AS64999 · tags phishing"
    assert r.data["liens"][0] == "https://urlscan.io/result/aaaa-1/" and r.data["tags"] == ["phishing"]
    assert r.data["periode_couverte"].startswith("30 derniers jours")


def test_ip_uses_page_ip():
    def handler(request):
        assert request.url.params["q"] == 'page.ip:"9.9.9.1"'
        return httpx.Response(200, json=FOUND)
    r = _run("9.9.9.1", handler, None)
    assert r.data["domaines_vus"] == [D]


def test_nothing_published_is_absent():
    r = _run(D, lambda req: httpx.Response(200, json={"results": [], "total": 0, "has_more": False}))
    assert r.exists is False and r.data["analyses"] == 0


def test_quota_is_unknown():
    r = _run(D, lambda req: httpx.Response(429, json={"message": "Rate limit"}))
    assert r.exists is None and "429" in r.error


@pytest.mark.live
def test_live_example_com_and_invented():
    async def go(raw):
        async with httpx.AsyncClient() as c:
            return (await run(parse_input(raw, InputType.DOMAIN), c))[0]
    r = asyncio.run(go("example.com"))
    assert r.exists is True and r.data["dernieres"] and all("example.com" in u for u in r.data["dernieres"][:3])
    assert asyncio.run(go("zzqxnonexist-pandite-0912.com")).exists is False

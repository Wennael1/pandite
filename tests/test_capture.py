"""Capture de preuve à la demande (app/core/capture.py et routes), hors ligne sauf le test marqué live."""
import asyncio
import hashlib

import pytest
from fastapi.testclient import TestClient

from app.core import capture, store


@pytest.fixture()
def public(monkeypatch):
    """Résolution simulée : *.test et example.com publics, le reste privé."""
    async def fake(host):
        return host.endswith(".test") or host == "example.com"
    monkeypatch.setattr(capture, "is_public_host", fake)


def test_available_and_sha256():
    assert capture.available() in (True, False)
    assert capture.sha256(b"abc") == hashlib.sha256(b"abc").hexdigest()


def test_check_url(public):
    run = lambda u: asyncio.run(capture.check_url(u))  # noqa: E731
    assert run(" https://exemple.test/profil ") == "https://exemple.test/profil"
    for bad in ("ftp://exemple.test/", "https://a:b@exemple.test/", "javascript:alert(1)", "http://192.168.1.1/"):
        with pytest.raises(capture.CaptureRefused):
            run(bad)


def test_host_guard(public):
    guard = capture.HostGuard()
    run = lambda u: asyncio.run(guard.allowed(u))  # noqa: E731
    assert run("data:image/png;base64,AA") and run("https://cdn.exemple.test/a.js")
    assert not run("file:///etc/passwd") and not run("http://intranet.local/")
    assert not run("http://intranet.local/b")
    assert guard.blocked == ["intranet.local"] and guard.cache == {"cdn.exemple.test": True, "intranet.local": False}


class FakeResponse:
    def __init__(self, status, location=None):
        self.status = status
        self.headers = {"location": location} if location else {}


class FakeRoute:
    def __init__(self, url, chain):
        self.request = type("Req", (), {"url": url})()
        self.chain = chain  # url -> FakeResponse
        self.fetched, self.done = [], None

    async def fetch(self, url, max_redirects, timeout):
        assert max_redirects == 0
        self.fetched.append(url)
        return self.chain[url]

    async def fulfill(self, response=None, status=None, headers=None):
        self.done = ("fulfill", response.status if response else status, (headers or {}).get("location"))

    async def abort(self, reason):
        self.done = ("abort", reason)

    async def continue_(self):
        self.done = ("continue",)


def route(url, chain):
    r = FakeRoute(url, chain)
    asyncio.run(capture.guarded_route(r, capture.HostGuard()))
    return r


def test_guarded_route_follows_and_checks_every_redirect(public):
    plain = route("https://exemple.test/u", {"https://exemple.test/u": FakeResponse(200)})
    assert plain.done == ("fulfill", 200, None)
    hop = route("http://exemple.test/u", {"http://exemple.test/u": FakeResponse(301, "https://exemple.test/u/"),
                                          "https://exemple.test/u/": FakeResponse(200)})
    assert hop.done == ("fulfill", 302, "https://exemple.test/u/") and len(hop.fetched) == 2
    private = route("https://exemple.test/r", {"https://exemple.test/r": FakeResponse(302, "http://intranet.local/")})
    assert private.done == ("abort", "blockedbyclient") and private.fetched == ["https://exemple.test/r"]
    assert route("http://intranet.local/", {}).done == ("abort", "blockedbyclient")
    assert route("data:text/plain,x", {}).done == ("continue",)
    loop = route("https://exemple.test/l", {"https://exemple.test/l": FakeResponse(302, "/l")})
    assert loop.done == ("abort", "failed")


def page(png=b"\x89PNG fake", html=b"<html>fictif</html>"):
    return {"final_url": "https://exemple.test/u/", "status": 200, "title": "Profil fictif", "png": png,
            "html": html, "browser": "Chromium 1.0", "truncated": False, "blocked_hosts": []}


def test_capture_hashes_and_limits(public, monkeypatch):
    async def render(url):
        return page()
    monkeypatch.setattr(capture, "_render", render)
    shot = asyncio.run(capture.capture("https://exemple.test/u"))
    assert shot["png_sha256"] == hashlib.sha256(b"\x89PNG fake").hexdigest()
    assert shot["html_sha256"] == hashlib.sha256(b"<html>fictif</html>").hexdigest()
    assert shot["captured_at"].endswith("Z") and shot["url"] == "https://exemple.test/u"

    async def heavy(url):
        return page(html=b"x" * (capture.MAX_HTML + 1))
    monkeypatch.setattr(capture, "_render", heavy)
    with pytest.raises(capture.CaptureRefused):
        asyncio.run(capture.capture("https://exemple.test/u"))
    monkeypatch.setattr(capture, "available", lambda: False)
    with pytest.raises(capture.CaptureUnavailable):
        asyncio.run(capture.capture("https://exemple.test/u"))


def test_render_reports_missing_chromium(monkeypatch):
    pytest.importorskip("playwright")
    import playwright.async_api as pw

    class Chromium:
        async def launch(self):
            raise pw.Error("Executable doesn't exist at /nulle/part — run playwright install")

    class Fake:
        async def __aenter__(self):
            return type("P", (), {"chromium": Chromium()})()

        async def __aexit__(self, *exc):
            return False

    monkeypatch.setattr(pw, "async_playwright", lambda: Fake())
    with pytest.raises(capture.CaptureUnavailable, match="playwright install chromium"):
        asyncio.run(capture._render("https://exemple.test/"))


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr("app.core.sessions.DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "pandite.db")
    from app.main import app
    with TestClient(app) as c:
        c.post("/api/terms")
        yield c


def test_capture_routes(client, monkeypatch):
    async def fake(url):
        if "refuse" in url:
            raise capture.CaptureRefused("adresse refusée : elle ne pointe pas vers un serveur public")
        if "absent" in url:
            raise capture.CaptureUnavailable(capture.MISSING)
        if "panne" in url:
            raise TimeoutError()
        p = page()
        return {"url": url, "captured_at": "2026-01-01T00:00:00.000Z", "method": "test", **p,
                "png_sha256": capture.sha256(p["png"]), "html_sha256": capture.sha256(p["html"])}
    monkeypatch.setattr(capture, "capture", fake)
    r = client.post("/api/captures", json={"url": "https://exemple.test/u", "result_key": "account|exemple.test|u"})
    assert r.status_code == 200 and r.json()["result_key"] == "account|exemple.test|u" and "png" not in r.json()
    cid = r.json()["id"]
    listing = client.get("/api/captures").json()
    assert [c["id"] for c in listing["items"]] == [cid] and "available" in listing
    png = client.get(f"/api/captures/{cid}/png")
    assert png.headers["content-type"] == "image/png" and png.content == b"\x89PNG fake"
    assert png.headers["x-content-sha256"] == capture.sha256(b"\x89PNG fake")
    html = client.get(f"/api/captures/{cid}/html")
    assert html.headers["content-type"] == "application/octet-stream" and "attachment" in html.headers["content-disposition"]
    assert html.headers["content-security-policy"] == "sandbox"
    assert client.get(f"/api/captures/{cid}/pdf").status_code == 422
    assert client.post("/api/captures", json={"url": "https://refuse.test/x"}).status_code == 422
    assert client.post("/api/captures", json={"url": "https://absent.test/x"}).status_code == 503
    assert client.post("/api/captures", json={"url": "https://panne.test/x"}).status_code == 502
    monkeypatch.setattr(store, "MAX_CAPTURES", 1)
    assert client.post("/api/captures", json={"url": "https://exemple.test/v"}).status_code == 409
    assert client.delete(f"/api/captures/{cid}").status_code == 204
    assert client.delete(f"/api/captures/{cid}").status_code == 404
    assert client.get(f"/api/captures/{cid}/png").status_code == 404


def test_captures_are_erased_and_purged(client, monkeypatch):
    sid = client.cookies.get("pandite_sid")
    asyncio.run(store.capture_add(sid, "", {"png_sha256": "a", "html_sha256": "b"}, b"p", b"h"))
    asyncio.run(store.capture_add("o" * 43, "", {"png_sha256": "a", "html_sha256": "b"}, b"p", b"h"))
    client.delete("/api/dossier")  # « Nouvelle analyse »
    assert asyncio.run(store.captures_list(sid)) == []
    asyncio.run(store.capture_add(sid, "", {"png_sha256": "a", "html_sha256": "b"}, b"p", b"h"))
    client.delete("/api/me")
    assert asyncio.run(store.captures_list(sid)) == [] and len(asyncio.run(store.captures_list("o" * 43))) == 1
    import time
    store.purge(now=time.time() + (store.HISTORY_DAYS + 1) * 86400)
    assert asyncio.run(store.captures_list("o" * 43)) == []


@pytest.mark.live
def test_live_capture_of_a_reserved_example_page():
    if not capture.available():
        pytest.skip("Playwright absent")
    shot = asyncio.run(capture.capture("http://example.com/"))
    assert shot["status"] == 200 and shot["png"].startswith(b"\x89PNG") and len(shot["png_sha256"]) == 64

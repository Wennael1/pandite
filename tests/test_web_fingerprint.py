"""Empreinte web : analyse des en-têtes / HTML (hors ligne) et parcours simulé du site."""
import asyncio

import httpx
import pytest

from app.core import store
from app.core.inputs import parse_input
from app.modules import web_fingerprint as wf


@pytest.fixture(autouse=True)
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "pandite.db")


PAGE = """<html><head><title> Ma  Boutique &amp; Co </title>
<meta name="generator" content="WordPress 6.4.2">
<script src="/wp-content/themes/x/jquery-3.6.0.min.js"></script>
<script async src="https://www.googletagmanager.com/gtag/js?id=G-ABC123XYZ"></script>
<script>gtag('config', 'UA-1234567-2');</script></head><body></body></html>"""


def test_header_cookie_body_detection():
    h = httpx.Headers([("server", "nginx/1.24"), ("x-powered-by", "PHP/8.2"), ("cf-ray", "abc-CDG"),
                       ("strict-transport-security", "max-age=1"), ("set-cookie", "PHPSESSID=1; path=/"),
                       ("set-cookie", "__cf_bm=x; secure")])
    assert wf.header_tech(h) == ["PHP", "nginx"]
    assert wf.waf_cdn(h) == ["Cloudflare"]
    names = wf.cookie_names(h.get_list("set-cookie"))
    assert names == ["PHPSESSID", "__cf_bm"] and wf.cookie_tech(names) == ["PHP", "Cloudflare"]
    assert wf.cookie_tech(["SESS0123456789abcdef0123456789abcdef", "session"]) == ["Drupal"]
    present, missing = wf.security_headers(h, https=True)
    assert present == ["HSTS"] and "CSP" in missing and "X-Frame-Options" in missing
    assert "HSTS (site en http)" in wf.security_headers(h, https=False)[1]
    body = wf.body_tech(PAGE)
    assert "WordPress" in body and "jQuery 3.6.0" in body and "Google Analytics" in body
    assert wf.generator(PAGE) == "WordPress 6.4.2" and wf.title(PAGE) == "Ma Boutique & Co"
    assert wf.tracking_ids(PAGE) == ["G-ABC123XYZ", "UA-1234567-2"]


def test_robots_and_security_txt():
    rb = wf.parse_robots("User-agent: *\nDisallow: /admin/ # privé\nDisallow: /admin/\nAllow: /\n"
                         "Sitemap: https://ex.com/sm.xml\nDisallow:\n")
    assert rb == {"disallow": ["/admin/"], "disallow_count": 1, "sitemaps": ["https://ex.com/sm.xml"]}
    sec = wf.parse_security_txt("Contact: mailto:security@ex.com\nExpires: 2027-01-01T00:00:00Z\nFoo: bar\n")
    assert sec == {"contact": ["mailto:security@ex.com"], "expires": ["2027-01-01T00:00:00Z"]}


def _run(handler, monkeypatch, domain="ex.com"):
    async def public(host):
        return host.endswith("ex.com")
    monkeypatch.setattr(wf, "_is_public_host", public)

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            return await wf.run(parse_input(domain), c)
    return asyncio.run(go())


def test_run_follows_redirects_and_reads_standard_files(monkeypatch):
    seen = []

    def handler(req):
        seen.append(str(req.url))
        assert "Mozilla" in req.headers["user-agent"]
        u = str(req.url)
        if u == "https://ex.com/":
            return httpx.Response(301, headers={"location": "https://www.ex.com/"})
        if u == "https://www.ex.com/":
            return httpx.Response(200, html=PAGE, headers={"server": "Apache", "x-frame-options": "DENY"})
        if u == "https://www.ex.com/robots.txt":
            return httpx.Response(200, text="Disallow: /private/\nSitemap: https://www.ex.com/s.xml")
        if u == "https://www.ex.com/.well-known/security.txt":
            return httpx.Response(200, text="Contact: https://ex.com/report")
        if u == "https://www.ex.com/s.xml":
            return httpx.Response(200, text="<urlset><url><loc>https://www.ex.com/a</loc></url></urlset>",
                                  headers={"content-type": "application/xml"})
        return httpx.Response(404)

    r = _run(handler, monkeypatch)[0]
    d = r.data
    assert r.exists is True and r.category == "info"
    assert d["redirections"] == ["https://ex.com/", "https://www.ex.com/"] and d["url_finale"] == "https://www.ex.com/"
    assert d["titre"] == "Ma Boutique & Co" and d["technologies"][0] == "WordPress 6.4.2" and "Apache" in d["technologies"]
    assert d["robots_txt"]["disallow"] == ["/private/"] and d["security_txt"]["contact"] == ["https://ex.com/report"]
    assert d["sitemap"] == {"url": "https://www.ex.com/s.xml", "entrees": 1, "exemples": ["https://www.ex.com/a"]}
    assert "X-Frame-Options" in d["entetes_securite_presents"]
    # aucun chemin du robots.txt n'est visité
    assert not any("/private/" in u for u in seen)


def test_html_404_is_not_robots_and_ssrf_redirect_blocked(monkeypatch):
    def handler(req):
        u = str(req.url)
        if u == "https://ex.com/":
            return httpx.Response(200, html="<title>x</title>")
        if u.endswith("/robots.txt"):
            return httpx.Response(200, html="<!doctype html><title>accueil</title>")
        if u.endswith("sitemap.xml"):
            return httpx.Response(302, headers={"location": "http://169.254.169.254/latest/"})
        return httpx.Response(404)

    d = _run(handler, monkeypatch)[0].data
    assert "robots_txt" not in d and "sitemap" not in d


def test_unreachable_site_is_unknown(monkeypatch):
    def handler(req):
        raise httpx.ConnectError("refused")
    r = _run(handler, monkeypatch)[0]
    assert r.exists is None and "injoignable" in r.error


@pytest.mark.live
def test_live_python_org():
    async def go():
        async with httpx.AsyncClient() as c:
            return await wf.run(parse_input("python.org"), c)
    d = asyncio.run(go())[0].data
    assert d["url_finale"].startswith("https://www.python.org") and "HSTS" in d["entetes_securite_presents"]

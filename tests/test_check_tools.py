"""scripts/check_tools.py : classement des liens sur réponses simulées (aucune requête réseau)."""
import asyncio
import json

import httpx

from scripts import check_tools as ct

PARKED_PAGE = "<html><body><h1>example-outil.net</h1><p>This domain is for sale!</p></body></html>"


def handler(request: httpx.Request) -> httpx.Response:
    host, path = request.url.host, request.url.path
    if host == "ok.example":
        return httpx.Response(200, text="<html>" + "outil " * 20_000 + "for sale" + "</html>")
    if host == "gone.example":
        return httpx.Response(404, text="introuvable")
    if host == "moved.example":
        return httpx.Response(301, headers={"Location": "https://new.example/accueil"})
    if host == "new.example":
        return httpx.Response(200, text="<html>nouvelle adresse</html>")
    if host == "parked.example":
        return httpx.Response(200, text=PARKED_PAGE)
    if host == "lander.example" and path == "/":
        return httpx.Response(302, headers={"Location": "/lander"})
    if host == "lander.example":
        return httpx.Response(200, text="<html><script>window.location='/lander'</script></html>")
    if host == "sold.example":
        return httpx.Response(302, headers={"Location": "https://www.hugedomains.com/domain_profile.cfm?d=sold.example"})
    if host == "www.hugedomains.com":
        return httpx.Response(200, text="<html>" + "x" * 200_000 + "</html>")
    if host == "bot.example":
        return httpx.Response(403, text="Just a moment...")
    if host == "slow.example":
        raise httpx.ReadTimeout("trop long", request=request)
    if host in ("nxdomain.example", "refused.example"):
        raise httpx.ConnectError("échec", request=request)
    return httpx.Response(500)


async def fake_resolves(host):
    return host != "nxdomain.example"


def check(urls):
    catalog = {"categories": [{"id": "test", "title": "Test", "tools": [
        {"name": f"outil {i}", "url": url, "use": "essai", "access": "gratuit"} for i, url in enumerate(urls)]}]}

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler), follow_redirects=True) as client:
            return await ct.check_catalog(catalog, client, timeout=1, resolves=fake_resolves)

    return catalog, asyncio.run(go())


def test_states():
    urls = ["https://ok.example/", "https://gone.example/", "https://moved.example/", "https://parked.example/",
            "https://lander.example/", "https://sold.example/", "https://bot.example/", "https://slow.example/",
            "https://nxdomain.example/", "https://refused.example/", "https://broken.example/"]
    _, results = check(urls)
    state = {url: results[url]["state"] for url in urls}
    assert state == {
        "https://ok.example/": ct.OK,  # « for sale » sur une longue page : pas un parking
        "https://gone.example/": ct.DEAD,
        "https://moved.example/": ct.OK,
        "https://parked.example/": ct.PARKED,
        "https://lander.example/": ct.PARKED,
        "https://sold.example/": ct.PARKED,
        "https://bot.example/": ct.BLOCKED,
        "https://slow.example/": ct.TIMEOUT,
        "https://nxdomain.example/": ct.DEAD,
        "https://refused.example/": ct.ERROR,
        "https://broken.example/": ct.ERROR,
    }
    moved = results["https://moved.example/"]
    assert moved["redirects"] == ["https://moved.example/"]
    assert moved["final_url"] == "https://new.example/accueil"
    assert moved["other_domain"] is True
    assert "redirige vers hugedomains.com" in results["https://sold.example/"]["reasons"]
    assert "domaine introuvable (nxdomain.example)" in results["https://nxdomain.example/"]["reasons"]
    assert all(r["seconds"] >= 0 for r in results.values())


def test_report_and_apply():
    catalog, results = check(["https://ok.example/", "https://gone.example/", "https://parked.example/",
                              "https://bot.example/", "https://gone.example/"])
    tools = catalog["categories"][0]["tools"]
    tools[0].update(status=ct.DEAD, checked_at="2026-01-01")  # ancien marquage devenu faux
    tools[3].update(status=ct.DEAD, checked_at="2026-01-01")  # anti-robot : marquage conservé

    report = ct.build_report(catalog, results, "2026-12-09T10:00:00+00:00")
    assert report["total"] == 5
    assert report["summary"] == {ct.OK: 1, ct.DEAD: 2, ct.PARKED: 1, ct.BLOCKED: 1}
    assert report["results"][1]["name"] == "outil 1" and report["results"][1]["category"] == "test"

    assert ct.apply_marks(catalog, results, "2026-12-09") == 3
    assert "status" not in tools[0] and "checked_at" not in tools[0]
    assert (tools[1]["status"], tools[1]["checked_at"]) == (ct.DEAD, "2026-12-09")
    assert (tools[4]["status"], tools[4]["checked_at"]) == (ct.DEAD, "2026-12-09")
    assert tools[2]["status"] == ct.PARKED
    assert tools[3]["checked_at"] == "2026-01-01"
    assert catalog["links_checked"] == "2026-12-09"


def test_main_writes_report_without_touching_catalog(tmp_path, monkeypatch):
    tools_file = tmp_path / "tools.json"
    catalog = {"categories": [{"id": "test", "title": "Test", "tools": [
        {"name": "mort", "url": "https://gone.example/", "use": "essai", "access": "gratuit"}]}]}
    original = json.dumps(catalog, ensure_ascii=False, indent=2) + "\n"
    tools_file.write_text(original, encoding="utf-8")
    real_client = httpx.AsyncClient
    monkeypatch.setattr(ct.httpx, "AsyncClient",
                        lambda **kw: real_client(transport=httpx.MockTransport(handler), **kw))

    report_file = tmp_path / "out" / "rapport.json"
    ct.main(["--tools", str(tools_file), "--report", str(report_file)])
    assert tools_file.read_text(encoding="utf-8") == original
    report = json.loads(report_file.read_text(encoding="utf-8"))
    assert report["summary"] == {ct.DEAD: 1} and report["checked_at"]

    ct.main(["--tools", str(tools_file), "--report", str(report_file), "--apply"])
    marked = json.loads(tools_file.read_text(encoding="utf-8"))["categories"][0]["tools"][0]
    assert marked["status"] == ct.DEAD and marked["checked_at"]

"""Contrôle du catalogue hors ligne avec le transport HTTP simulé de httpx."""

import asyncio
import json

import httpx

from scripts import check_tools as ct


def test_states_and_request_order():
    destinations = {
        "/moved": "https://new.example/accueil",
        "/same": "https://www.catalog.example/ok",
        "/sold": "https://www.hugedomains.com/listing",
    }
    requests = []

    def handler(request):
        path = request.url.path
        requests.append((request.method, path))
        if request.method == "HEAD":
            return httpx.Response(405)
        if path in destinations:
            return httpx.Response(301, headers={"Location": destinations[path]})
        if path == "/timeout":
            raise httpx.ReadTimeout("délai dépassé", request=request)
        if path == "/gone":
            return httpx.Response(404)
        if path == "/broken":
            return httpx.Response(503)
        if path == "/parked":
            return httpx.Response(200, html="<title>Domain&nbsp;for sale</title>")
        return httpx.Response(200, html="<title>Catalogue</title><p>Domain for sale</p>")

    async def check():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return [await ct.check_url(client, f"https://catalog.example/{path}") for path in
                    ("ok", "same", "moved", "gone", "broken", "timeout", "parked", "sold")]

    results = asyncio.run(check())
    assert [entry["state"] for entry in results] == [
        ct.OK, ct.OK, ct.MOVED, ct.CLIENT_ERROR, ct.SERVER_ERROR, ct.UNREACHABLE, ct.PARKED, ct.PARKED,
    ]
    assert results[2]["final_url"] == "https://new.example/accueil"
    assert results[3]["http_status"] == 404
    assert results[-1]["reason"] == "redirige vers www.hugedomains.com"
    assert ("GET", "/listing") not in requests
    assert requests[:2] == [("HEAD", "/ok"), ("GET", "/ok")]
    assert requests.count(("HEAD", "/ok")) == 1


def test_report_json_is_read_only_and_limits_concurrency(tmp_path, monkeypatch, capsys):
    catalog = tmp_path / "tools.json"
    tools = [{"name": f"Outil {i}", "url": f"https://catalog{i}.example/"} for i in range(12)]
    original = json.dumps({"categories": [{"id": "test", "tools": [*tools, tools[0]]}]})
    catalog.write_text(original, encoding="utf-8")
    monkeypatch.setattr(ct, "TOOLS_FILE", catalog)
    real_client = ct.httpx.AsyncClient
    active = peak = 0
    gets = []

    async def handler(request):
        nonlocal active, peak
        assert request.headers["User-Agent"] == ct.HEADERS["User-Agent"]
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0)
        active -= 1
        if request.method == "GET":
            gets.append(request.url)
        return httpx.Response(200)

    monkeypatch.setattr(ct.httpx, "AsyncClient",
                        lambda **kw: real_client(transport=httpx.MockTransport(handler), **kw))
    ct.main(["--json"])
    report = json.loads(capsys.readouterr().out)
    assert report["summary"] == {ct.OK: 13}
    assert report["results"][0]["category"] == "test"
    assert peak == 8
    assert len(gets) == 12
    assert catalog.read_text(encoding="utf-8") == original
    assert list(tmp_path.iterdir()) == [catalog]

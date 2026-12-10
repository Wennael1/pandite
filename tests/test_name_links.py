import asyncio
from urllib.parse import parse_qs, urlsplit

import httpx

from app.core import audit
from app.core.inputs import parse_input
from app.core.registry import discover
from app.core.runner import run_module
from app.modules.name_links import run


def test_links_are_encoded_and_unverified():
    rs = asyncio.run(run(parse_input("Camille Exemple"), None))
    assert len(rs) >= 15
    assert all(r.exists is None and r.data["kind"] == "search_link" for r in rs)
    google = next(r for r in rs if r.platform == "Google")
    assert parse_qs(urlsplit(google.url).query)["q"] == ['"Camille Exemple"']
    assert all(" " not in r.url for r in rs)


def test_search_links_are_informational_in_the_runner_and_journal():
    async def verify():
        specs = discover()
        query = parse_input("Camille Exemple")
        journal = []
        token = audit.search_log.set(journal)
        try:
            async with httpx.AsyncClient(transport=httpx.MockTransport(
                lambda _: httpx.Response(200, json={"results": [], "total_pages": 1})
            )) as client:
                for module in ("name_links", "name_companies"):
                    results = await run_module(specs[module], query, client)
                    links = [r for r in results if r.data.get("kind") == "search_link"]
                    assert links and all(r.exists is None and r.category == "link" and r.status_detail == "info"
                                         for r in links)
                    assert journal[-1]["status"] == "ok" and journal[-1]["causes"] == {}
                    assert journal[-1]["results"]["info"] == len(links)
                    assert "unknown" not in journal[-1]["results"]
        finally:
            audit.search_log.reset(token)

    asyncio.run(verify())

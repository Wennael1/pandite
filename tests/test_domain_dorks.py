"""Dorks de domaine : liens seulement, aucune requête."""
import asyncio
from urllib.parse import parse_qs, urlsplit

from app.core.inputs import parse_input
from app.modules import domain_dorks


def test_links_are_clickable_and_cover_requested_dorks():
    rs = asyncio.run(domain_dorks.run(parse_input("example.com"), None))
    assert all(r.exists is None and r.category == "link" and r.data["kind"] == "search_link" for r in rs)
    queries = " | ".join(parse_qs(urlsplit(r.url).query).get("q", [""])[0] for r in rs)
    for needle in ("site:example.com", "site:*.example.com", 'site:github.com "example.com"',
                   '"example.com" -site:example.com', "filetype:pdf"):
        assert needle in queries, needle
    for needle in ("ext:env", "ext:sql", "inurl:admin", 'intitle:"index of"', "pastebin"):
        assert needle not in queries
    hosts = {urlsplit(r.url).hostname for r in rs}
    assert hosts == {"www.google.com", "www.bing.com", "duckduckgo.com"}

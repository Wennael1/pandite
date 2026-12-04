import asyncio
from urllib.parse import parse_qs, urlsplit

from app.core.inputs import parse_input
from app.modules.name_links import run


def test_links_are_encoded_and_unverified():
    rs = asyncio.run(run(parse_input("Élodie D'Arcy"), None))
    assert len(rs) >= 15
    assert all(r.exists is None and r.data["kind"] == "search_link" for r in rs)
    google = next(r for r in rs if r.platform == "Google")
    assert parse_qs(urlsplit(google.url).query)["q"] == ['"Élodie D\'Arcy"']
    assert all(" " not in r.url for r in rs)

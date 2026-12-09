from urllib.parse import urlsplit

from fastapi.testclient import TestClient

from app.core import config, store
from app.main import app


EXCLUDED = {
    "haveibeenpwned.com", "dehashed", "breachdirectory", "snusbase", "scylla",
    "leaked.site", "intelx.io", "phonebook.cz", "whitepages.com", "truepeoplesearch.com",
    "thatsthem.com", "familytreenow.com", "192.com", "sync.me", "truecaller.com",
    "pimeyes.com", "facecheck.id", "fakenamegenerator.com",
}
SOCIAL_GROUPS = {
    "X", "Facebook", "Instagram", "Reddit", "YouTube", "Telegram",
    "Discord", "Twitch", "Steam", "Mastodon", "Multi",
}


def test_tools_available_without_terms(monkeypatch):
    monkeypatch.setattr(store, "init", lambda: None)
    monkeypatch.setattr(config, "ACCESS_PASSWORD", "")
    with TestClient(app) as client:
        page = client.get("/outils")
        catalog = client.get("/api/tools")

    assert page.status_code == 200
    assert page.headers["Cache-Control"] in ("no-cache", "no-store")
    assert "Boîte à outils" in page.text
    assert catalog.status_code == 200
    categories = catalog.json()["categories"]
    assert [category["id"] for category in categories] == [
        "pseudo", "email", "telephone", "nom", "domaine", "image", "reseaux",
        "entreprises", "archives", "cartes", "crypto", "transport", "divers",
    ]
    for category in categories:
        assert category["tools"]
        if category["id"] == "reseaux":
            assert {tool["group"] for tool in category["tools"]} == SOCIAL_GROUPS
        for tool in category["tools"]:
            assert tool["url"].startswith(("https://", "http://"))
            host = urlsplit(tool["url"]).hostname
            assert host
            host = host.rstrip(".")
            assert all(
                host != domain and not host.endswith("." + domain)
                if "." in domain else domain not in host.split(".")
                for domain in EXCLUDED
            ), tool["url"]
            assert 0 < len(tool["use"].split()) <= 8
            assert tool["access"] in {"gratuit", "freemium", "compte", "clé"}
            # marquage de scripts/check_tools.py --apply
            assert tool.get("status") in (None, "mort", "parqué")
            assert ("status" in tool) == ("checked_at" in tool)

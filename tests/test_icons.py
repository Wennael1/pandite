import asyncio

import httpx
import pytest

from app.core import icons


@pytest.fixture(autouse=True)
def tmp_cache(tmp_path, monkeypatch):
    monkeypatch.setattr(icons, "ICON_DIR", tmp_path / "icons")


def _get(domain):
    async def go():
        async with httpx.AsyncClient() as c:
            return await icons.get_icon(domain, c)
    return asyncio.run(go())


@pytest.mark.parametrize("d", ["localhost", "127.0.0.1", "a..b.com", "-x.com", "x.com/../etc", "exa mple.com"])
def test_rejects_bad_domains(d):
    assert _get(d) is None


def test_sniff():
    assert icons.sniff_type(b"\x89PNG\r\n\x1a\n...") == "image/png"
    assert icons.sniff_type(b"\x00\x00\x01\x00..") == "image/x-icon"
    assert icons.sniff_type(b"  <svg xmlns=...") == "image/svg+xml"
    assert icons.sniff_type(b"<html>") is None


@pytest.mark.live
@pytest.mark.parametrize("d", ["github.com", "www.gitlab.com", "gmail.com"])
def test_real_icons(d):
    got = _get(d)
    assert got is not None, d
    data, mtype = got
    assert mtype.startswith("image/") and len(data) > 100


@pytest.mark.live
def test_unknown_domain_negative_cache():
    assert _get("does-not-exist-osint.invalid") is None
    assert (icons.ICON_DIR / "does-not-exist-osint.invalid.none").exists()

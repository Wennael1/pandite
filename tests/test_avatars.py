"""Empreintes synthétiques et signal de concordance en fin d'enquête."""
import asyncio
import io
from contextlib import asynccontextmanager

import httpx
import pytest
from PIL import Image, ImageDraw

from app.core import avatars, imint, investigation
from app.core.inputs import parse_input
from app.core.models import InputType, Result
from app.core.registry import ModuleSpec


def picture(fmt="PNG", size=64):
    img = Image.new("RGB", (64, 64), "white")
    draw = ImageDraw.Draw(img)
    draw.ellipse((4, 8, 39, 43), fill="black")
    draw.rectangle((30, 30, 55, 55), fill="gray")
    output = io.BytesIO()
    img.resize((size, size), Image.Resampling.LANCZOS).save(output, format=fmt)
    return output.getvalue()


def test_fingerprint_matches_reencoded_avatar():
    first = avatars.fingerprint(picture())
    second = avatars.fingerprint(picture("WEBP", 128))
    assert first is not None and second is not None and first.sha256 != second.sha256
    assert first.matches(second)


def test_blank_and_invalid_images():
    output = io.BytesIO()
    Image.new("RGB", (64, 64), "white").save(output, format="PNG")
    assert avatars.fingerprint(output.getvalue()) is None
    assert avatars.fingerprint(b"invalid") is None


@pytest.mark.parametrize("default", [
    "https://cdn.example.org/default-avatar.png",
    "https://cdn.example.org/avatars/original/missing.png",
    "https://cdn.example.org/embed/avatars/0.png",
])
def test_default_avatar_filtered(default):
    assert avatars.avatar_url({"avatar": default}) is None
    assert avatars.avatar_url({"avatar": "https://cdn.example.org/1.png", "avatar_is_default": True}) is None


def test_investigation_only_records_avatar_as_signal(monkeypatch):
    fetched = []
    domain_a, domain_b, domain_c = "a.example", "b.example", "c.example"

    @asynccontextmanager
    async def stream(url, **kwargs):
        fetched.append(url)
        request = httpx.Request("GET", url)
        yield httpx.Response(200, request=request, headers={"Content-Type": "image/png"}, content=picture())

    async def profiles(query, client):
        return [
            Result(module="demo", platform="A", domain=domain_a, exists=True,
                   data={"avatar": f"https://{domain_a}/portrait.png"}),
            Result(module="demo", platform="B", domain=domain_b, exists=True,
                   data={"image": f"https://{domain_b}/portrait.png"}),
            Result(module="demo", platform="C", domain=domain_c, exists=True,
                   data={"avatar": f"https://{domain_c}/default-avatar.png"}),
        ]

    async def go():
        spec = ModuleSpec("demo", frozenset({InputType.USERNAME}), profiles)
        async with httpx.AsyncClient() as client:
            return [event async for event in investigation.investigate(parse_input("@panditezzq"), [spec], client)]

    monkeypatch.setattr(imint, "public_stream", stream)
    events = asyncio.run(go())
    rows = events[0].payload["results"]
    assert sorted(fetched) == [f"https://{host}/portrait.png" for host in (domain_a, domain_b)]
    assert [r.confirmation for r in rows] == ["possible", "possible", "possible"]
    assert "même avatar sur B" in rows[0].confirmation_reason
    assert "même avatar sur A" in rows[1].confirmation_reason
    assert "même avatar" not in rows[2].confirmation_reason


@pytest.mark.live
def test_live_public_avatar():
    async def go():
        async with httpx.AsyncClient(timeout=10) as client:
            response = await client.get("https://public.api.bsky.app/xrpc/app.bsky.actor.getProfile",
                                        params={"actor": "bsky.app"})
            response.raise_for_status()
        return await avatars.fingerprint_url(response.json()["avatar"])

    assert asyncio.run(go()) is not None

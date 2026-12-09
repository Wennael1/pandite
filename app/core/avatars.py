"""Empreintes des avatars publics, calculées en mémoire le temps d'une enquête."""
import asyncio
import hashlib
import io
import re
from collections.abc import Iterable
from dataclasses import dataclass
from urllib.parse import urlsplit

import httpx
from PIL import Image, ImageOps

from app.core.imint import dhash, fetch_image

MAX_AVATARS = 16
MAX_BYTES = 2 * 1024 * 1024
MAX_PIXELS = 4_000_000
DEFAULT_AVATAR = re.compile(r"default|placeholder|identicon|initials|(?:^|/)(?:missing|guest|anonymous)[./]|/embed/avatars/",
                            re.I)


@dataclass(frozen=True)
class AvatarHash:
    sha256: str
    perceptual: str | None

    def matches(self, other: "AvatarHash") -> bool:
        return self.sha256 == other.sha256 or (self.perceptual is not None and self.perceptual == other.perceptual)


GRAVATAR_HOSTS = ("www.gravatar.com", "gravatar.com", "secure.gravatar.com")
GRAVATAR_PATH = re.compile(r"/avatar/([0-9a-f]{32}|[0-9a-f]{64})")


def gravatar_hash(url) -> str | None:
    """Empreinte (MD5 ou SHA-256) de l'email d'un compte, lue dans l'URL Gravatar de son avatar.

    Docker Hub et GitLab servent l'avatar par https://…gravatar.com/avatar/<empreinte> : elle est calculée
    depuis l'email du compte et se compare à celle de l'email cherché (investigation.confirm)."""
    if not isinstance(url, str) or not url:
        return None
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.hostname not in GRAVATAR_HOSTS:
        return None
    match = GRAVATAR_PATH.fullmatch(parts.path)
    return match.group(1) if match else None


def avatar_url(data: dict) -> str | None:
    if data.get("avatar_is_default"):
        return None
    raw = data.get("avatar") or data.get("image")
    if not isinstance(raw, str) or not raw or len(raw) > 2048:
        return None
    try:
        url = httpx.URL(raw)
    except httpx.InvalidURL:
        return None
    if url.scheme != "https" or not url.host or url.userinfo:
        return None
    if DEFAULT_AVATAR.search(url.path) or url.params.get("forcedefault") in ("y", "1", "true"):
        return None
    return str(url.copy_with(fragment=None))


def fingerprint(content: bytes) -> AvatarHash | None:
    """dHash sur deux axes et SHA-256, avec rejet des images minuscules ou presque unies."""
    if len(content) > MAX_BYTES:
        return None
    try:
        with Image.open(io.BytesIO(content)) as image:
            if min(image.size) < 16 or image.width * image.height > MAX_PIXELS:
                return None
            gray = ImageOps.exif_transpose(image).convert("L")
            low, high = gray.resize((9, 9), Image.Resampling.LANCZOS).getextrema()
            if high - low < 24:
                return None
            horizontal = dhash(gray)
            vertical = dhash(gray.transpose(Image.Transpose.TRANSPOSE))
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        return None
    bits = int(horizontal + vertical, 16).bit_count()
    perceptual = horizontal + vertical if 16 <= bits <= 112 else None
    return AvatarHash(hashlib.sha256(content).hexdigest(), perceptual)


async def fingerprint_url(url: str) -> AvatarHash | None:
    try:
        content = await fetch_image(url, max_bytes=MAX_BYTES)
        return await asyncio.to_thread(fingerprint, content)
    except (httpx.HTTPError, ValueError):
        return None


async def fingerprint_urls(urls: Iterable[str]) -> dict[str, AvatarHash]:
    """Déduplique les téléchargements et borne le délai total de comparaison."""
    semaphore = asyncio.Semaphore(4)
    hashes: dict[str, AvatarHash] = {}

    async def collect(url: str) -> None:
        async with semaphore:
            match = await fingerprint_url(url)
            if match is not None:
                hashes[url] = match

    try:
        candidates = list(dict.fromkeys(urls))[:MAX_AVATARS]
        await asyncio.wait_for(asyncio.gather(*(collect(url) for url in candidates), return_exceptions=True), timeout=5)
    except TimeoutError:
        pass  # Les images déjà traitées restent comparables.
    return hashes

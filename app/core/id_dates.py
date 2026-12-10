"""Dates UTC d'identifiants de comptes.

Formats : https://docs.x.com/fundamentals/x-ids
https://github.com/twitter-archive/snowflake/blob/snowflake-2010/src/main/scala/com/twitter/service/snowflake/IdWorker.scala
https://docs.discord.com/developers/reference#snowflakes
https://docs.github.com/en/rest/users/users#get-a-user-using-their-id
https://github.com/mastodon/mastodon/blob/main/lib/mastodon/snowflake.rb (horodatage en ms << 16)
"""
import re
from datetime import datetime, timedelta, timezone

import httpx

from app.core.http import PANDITE_UA, get_with_retry

UNIX_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
DISCORD_EPOCH_MS = 1420070400000
X_EPOCH_MS = 1288834974657
# avant la migration Snowflake de Mastodon, les ID de comptes étaient séquentiels (1, 2, 3…)
MASTODON_SNOWFLAKE_START = datetime(2016, 3, 1, tzinfo=timezone.utc)
# https://devcommunity.x.com/t/migration-of-twitter-core-entities-to-64-bit-ids/56881
X_USER_MIGRATION = datetime(2016, 2, 1, tzinfo=timezone.utc)


def _numeric_id(value: int | str) -> int | None:
    if isinstance(value, str) and re.fullmatch(r"[0-9]{1,20}", value):
        value = int(value)
    return value if type(value) is int and 0 < value < 2**64 else None


def _snowflake_date(value: int | str, epoch_ms: int) -> datetime | None:
    number = _numeric_id(value)
    if number is None:
        return None
    created = UNIX_EPOCH + timedelta(milliseconds=epoch_ms + (number >> 22))
    return created if created <= datetime.now(timezone.utc) else None


def discord_created_at(user_id: int | str) -> datetime | None:
    """Date encodée par le snowflake Discord fourni."""
    return _snowflake_date(user_id, DISCORD_EPOCH_MS)


def x_created_at(user_id: int | str) -> datetime | None:
    """Date encodée par un ID de compte X postérieur à la migration Snowflake."""
    created = _snowflake_date(user_id, X_EPOCH_MS)
    return created if created is not None and created >= X_USER_MIGRATION else None


def mastodon_created_at(account_id: int | str) -> datetime | None:
    """Heure de création encodée par un ID de compte Mastodon local ; None pour un ID séquentiel ancien."""
    number = _numeric_id(account_id)
    if number is None:
        return None
    created = UNIX_EPOCH + timedelta(milliseconds=number >> 16)
    return created if MASTODON_SNOWFLAKE_START <= created <= datetime.now(timezone.utc) else None


async def github_created_at(account_id: int | str, client: httpx.AsyncClient) -> datetime | None:
    """Lit created_at dans l'API GitHub publique par ID numérique."""
    number = _numeric_id(account_id)
    if number is None:
        return None
    try:
        response = await get_with_retry(client, f"https://api.github.com/user/{number}", follow_redirects=False,
                                        headers={"Accept": "application/vnd.github+json", "User-Agent": PANDITE_UA})
        response.raise_for_status()
        profile = response.json()
        if not isinstance(profile, dict) or profile.get("id") != number:
            return None
        timestamp = profile.get("created_at")
        if isinstance(timestamp, str):
            created = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
            if created.tzinfo is not None:
                return created.astimezone(timezone.utc)
    except (httpx.HTTPError, ValueError):
        return None
    return None

def explicit_created_at(data: dict) -> str | None:
    """Normalise les dates explicites et préserve la précision du jour."""
    for key in ("created_at", "createdAt", "created"):
        value = data.get(key)
        if isinstance(value, str) and re.match(r"^\d{4}-\d{2}-\d{2}", value):
            try:
                return datetime.fromisoformat(value.replace("Z", "+00:00")).date().isoformat()
            except ValueError:
                continue
    return None

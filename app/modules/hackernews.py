"""Profil public Hacker News (API Firebase officielle, sans clé).

GET https://hacker-news.firebaseio.com/v0/user/<pseudo>.json (testé le 2026-12-09) :
{"id", "created" (horodatage Unix), "karma", "about" (HTML), "submitted": [...]} ; inconnu -> null.
Le pseudo est sensible à la casse (« pg » existe, « PG » renvoie null).

WhatsMyName couvre l'existence ; ce module ajoute la date de création, le karma et la bio, dont
les emails et pseudos « AKA » deviennent des pivots (comme la bio 9GAG).
"""
import html
import re
from datetime import datetime, timezone

import httpx

from app.core.http import PANDITE_UA, get_with_retry
from app.core.models import InputType, Pivot, Query, Result
from app.core.profile_text import extract_aka, extract_emails
from app.core.registry import module

API = "https://hacker-news.firebaseio.com/v0/user"
USERNAME = re.compile(r"[A-Za-z0-9_-]{2,15}")
HEADERS = {"Accept": "application/json", "User-Agent": PANDITE_UA}
TAG = re.compile(r"<[^>]+>")


def about_text(raw) -> str:
    """HTML de la bio -> texte (paragraphes sur des lignes séparées)."""
    if not isinstance(raw, str):
        return ""
    text = re.sub(r"<p>|<br\s*/?>", "\n", raw, flags=re.I)
    return html.unescape(TAG.sub("", text)).strip()


@module(name="hackernews", inputs={InputType.USERNAME}, timeout=18, description="Profil public Hacker News")
async def run(query: Query, client: httpx.AsyncClient) -> list[Result]:
    username = query.value.lstrip("@")
    base = dict(module="hackernews", platform="Hacker News", domain="news.ycombinator.com")
    if not USERNAME.fullmatch(username):
        return [Result(**base, exists=False)]
    try:
        response = await get_with_retry(client, f"{API}/{username}.json", headers=HEADERS, follow_redirects=False)
        response.raise_for_status()
        user = response.json()
    except httpx.HTTPStatusError as exc:
        return [Result(**base, exists=None, error=f"API Hacker News : HTTP {exc.response.status_code}")]
    except httpx.HTTPError as exc:
        return [Result(**base, exists=None, error=f"API Hacker News : {type(exc).__name__}")]
    except ValueError:
        return [Result(**base, exists=None, error="Réponse Hacker News inattendue")]
    if user is None:
        return [Result(**base, exists=False)]
    if not isinstance(user, dict) or user.get("id") != username:
        return [Result(**base, exists=None, error="Réponse Hacker News inattendue")]

    about = about_text(user.get("about"))
    created = user.get("created")
    data = {"username": username, "karma": user.get("karma") if type(user.get("karma")) is int else None,
            "created": datetime.fromtimestamp(created, timezone.utc).isoformat() if type(created) is int else None,
            "bio": about or None}
    pivots = [Pivot(type=InputType.USERNAME, value=a, source=f"Hacker News : « AKA » dans la bio de {username}")
              for a in extract_aka(about) if a.lower() != username.lower()]
    pivots += [Pivot(type=InputType.EMAIL, value=e, source=f"Hacker News : email dans la bio de {username}")
               for e in extract_emails(about)]
    return [Result(**base, exists=True, url=f"https://news.ycombinator.com/user?id={username}",
                   evidence_url=f"{API}/{username}.json",
                   data={k: v for k, v in data.items() if v is not None}, pivots=pivots)]

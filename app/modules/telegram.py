"""Page publique t.me d'un pseudo Telegram (sans compte ni clé).

https://t.me/<pseudo> (testé le 2026-12-09) : un pseudo attribué affiche un bloc
<div class="tgme_page_title"><span dir="auto">Nom affiché</span></div>, puis tgme_page_extra
(« @pseudo » pour une personne, « N subscribers » pour une chaîne, « N members » pour un groupe,
« N monthly users » pour un robot), tgme_page_description (bio) et tgme_page_photo_image (avatar).
Pseudo libre : og:title « Telegram: Contact @pseudo » et aucun tgme_page_title. Telegram n'affiche pas
toujours un compte existant (pseudos courts réservés, par exemple) : « absent » vaut « non visible sur t.me ».

WhatsMyName couvre l'existence (même marqueur) ; ce module ajoute le nom affiché, le type de compte,
l'audience et la bio, dont les emails et pseudos « AKA » deviennent des pivots.
"""
import html
import re

import httpx

from app.core.http import PANDITE_UA, get_with_retry
from app.core.models import InputType, Pivot, Query, Result
from app.core.profile_text import extract_aka, extract_emails
from app.core.registry import module

USERNAME = re.compile(r"[A-Za-z][A-Za-z0-9_]{3,31}")
HEADERS = {"User-Agent": PANDITE_UA, "Accept-Language": "en"}
TITLE = re.compile(r'<div class="tgme_page_title"[^>]*>\s*<span[^>]*>(.*?)</span>', re.S)
EXTRA = re.compile(r'<div class="tgme_page_extra"[^>]*>(.*?)</div>', re.S)
DESCRIPTION = re.compile(r'<div class="tgme_page_description[^"]*"[^>]*>(.*?)</div>', re.S)
PHOTO = re.compile(r'<img class="tgme_page_photo_image" src="(https://[^"]+)"')
TAG = re.compile(r"<[^>]+>")
COUNT = re.compile(r"([\d\s ]+)\s+(subscribers?|members?|monthly users?)", re.I)
KINDS = {"subscriber": "chaîne", "member": "groupe", "monthly user": "robot"}


def _text(fragment: str) -> str:
    return html.unescape(TAG.sub("", re.sub(r"<br\s*/?>", "\n", fragment))).strip()


def parse_page(page: str, username: str) -> dict | None:
    """Page t.me -> {display_name, kind, audience, bio, avatar} ; None si aucun compte n'est affiché."""
    title = TITLE.search(page)
    if not title:
        return None
    extra = " ".join(_text(m) for m in EXTRA.findall(page)).strip()
    count = COUNT.search(extra)
    if count:
        kind = KINDS[count.group(2).lower().rstrip("s")]
        audience = int(re.sub(r"\D", "", count.group(1)) or 0)
    else:
        kind = "personne" if extra.lower() == f"@{username.lower()}" else None
        audience = None
    description = DESCRIPTION.search(page)
    photo = PHOTO.search(page)
    return {"display_name": _text(title.group(1)) or None, "kind": kind, "audience": audience,
            "bio": _text(description.group(1)) if description else None,
            "avatar": html.unescape(photo.group(1)) if photo else None}


@module(name="telegram", inputs={InputType.USERNAME}, timeout=18, description="Page publique t.me (Telegram)")
async def run(query: Query, client: httpx.AsyncClient) -> list[Result]:
    username = query.value.lstrip("@")
    url = f"https://t.me/{username}"
    base = dict(module="telegram", platform="Telegram", domain="t.me", url=url)
    if not USERNAME.fullmatch(username):
        return [Result(**base, exists=False)]
    try:
        response = await get_with_retry(client, url, headers=HEADERS, follow_redirects=False)
    except httpx.HTTPError as exc:
        return [Result(**base, exists=None, error=f"t.me : {type(exc).__name__}")]
    if response.status_code != 200 or "tgme_page" not in response.text:
        return [Result(**base, exists=None, error=f"Réponse t.me inattendue (HTTP {response.status_code})")]
    profile = parse_page(response.text, username)
    if profile is None:
        return [Result(**base, exists=False)]
    bio = profile["bio"] or ""
    pivots = [Pivot(type=InputType.USERNAME, value=a, source=f"Telegram : « AKA » dans la bio de {username}")
              for a in extract_aka(bio) if a.lower() != username.lower()]
    pivots += [Pivot(type=InputType.EMAIL, value=e, source=f"Telegram : email dans la bio de {username}")
               for e in extract_emails(bio)]
    data = {"username": username, **profile}
    return [Result(**base, exists=True, data={k: v for k, v in data.items() if v not in (None, "")}, pivots=pivots)]

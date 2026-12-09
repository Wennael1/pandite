"""Profil Gravatar public de l'email (API JSON publique, sans clé).

Les comptes que la personne a liés à son Gravatar sont renvoyés comme comptes trouvés
(déclarés par la personne elle-même) et comme pivots. Seuls les comptes vérifiés sont relancés automatiquement.
"""
from __future__ import annotations

import hashlib

import httpx

from app.core.http import get_with_retry
from app.core.models import InputType, Pivot, Query, Result
from app.core.registry import module


def visible_accounts(entry: dict) -> list[dict]:
    return [a for a in entry.get("accounts") or [] if not a.get("is_hidden")]


def parse(entry: dict) -> dict:
    return {
        "username": entry.get("preferredUsername"),
        "display_name": entry.get("displayName"),
        "pronouns": entry.get("pronouns") or None,
        "location": entry.get("currentLocation") or None,
        "job_title": entry.get("job_title") or None,
        "company": entry.get("company") or None,
        "about": entry.get("aboutMe") or None,
        "avatar": entry.get("thumbnailUrl"),
        "accounts": [
            f"{a.get('name')}: {a.get('url')}" + ("" if a.get("verified") else " (non vérifié)")
            for a in visible_accounts(entry)
        ],
    }


def pivots(entry: dict) -> list[Pivot]:
    out = []
    if entry.get("preferredUsername"):
        # Le pseudo affiché par le profil reste déclaratif.
        out.append(Pivot(type=InputType.USERNAME, value=entry["preferredUsername"],
                         source="Gravatar : pseudo du profil", domain="gravatar.com", strong=False))
    for a in visible_accounts(entry):
        if a.get("username"):
            out.append(Pivot(type=InputType.USERNAME, value=a["username"].lstrip("@"),
                             source=f"Gravatar : compte {a.get('name')} lié", domain=a.get("domain"),
                             strong=a.get("verified") is True))
    return out


def linked_results(entry: dict, evidence_url: str | None = None) -> list[Result]:
    """Un compte trouvé par compte lié : la personne l'a déclaré elle-même sur son Gravatar."""
    return [
        Result(module="gravatar", platform=a.get("name") or a.get("domain") or "?", exists=True,
               url=a.get("url"), evidence_url=evidence_url, domain=a.get("domain"),
               data={"username": a.get("username"), "source": "lié depuis le profil Gravatar",
                     "verified_by_gravatar": a.get("verified") is True})
        for a in visible_accounts(entry) if a.get("url")
    ]


@module(name="gravatar", inputs={InputType.EMAIL}, timeout=20, description="Profil Gravatar public (nom, lieu, comptes liés)")
async def run(query: Query, client: httpx.AsyncClient) -> list[Result]:
    md5 = hashlib.md5(query.value.encode()).hexdigest()
    evidence_url = f"https://gravatar.com/{md5}.json"
    base = dict(module="gravatar", platform="Gravatar", domain="gravatar.com", evidence_url=evidence_url)
    r = await get_with_retry(client, evidence_url, headers={"User-Agent": "Mozilla/5.0"})
    if r.status_code == 404:
        return [Result(**base, exists=False, data={"md5": md5})]
    if r.status_code != 200:
        return [Result(**base, exists=None, error=f"HTTP {r.status_code}")]
    entry = r.json()["entry"][0]
    data = {"md5": md5, **parse(entry)}
    profile = Result(**base, exists=True, url=entry.get("profileUrl"), data=data, pivots=pivots(entry))
    return [profile, *linked_results(entry, evidence_url)]

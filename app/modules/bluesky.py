"""Profils publics via l'AppView de Bluesky, et anciens pseudos lus dans le journal d'audit PLC du DID.

plc.directory/<did>/log/audit (public, sans clé) liste chaque opération signée du DID : le champ
`handle` (opération « create » historique) ou `alsoKnownAs` (« at://pseudo ») donne le pseudo de l'époque.
Un ancien pseudo n'est qu'une proposition de pivot : il a pu être repris par quelqu'un d'autre ailleurs.
"""
import re

import httpx

from app.core.http import PANDITE_UA, get_with_retry
from app.core.inputs import DOMAIN_RE
from app.core.models import InputType, Pivot, Query, Result
from app.core.registry import module

API = "https://public.api.bsky.app/xrpc/app.bsky.actor.getProfile"
PLC = "https://plc.directory"
LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
PLC_DID = re.compile(r"did:plc:[a-z2-7]{24}")


def handle_history(log: list) -> list[dict]:
    """Opérations du journal d'audit -> [{"handle", "since"}] dans l'ordre, sans doublon consécutif."""
    history: list[dict] = []
    for entry in log:
        if not isinstance(entry, dict) or entry.get("nullified") or not isinstance(entry.get("operation"), dict):
            continue
        op = entry["operation"]
        if op.get("type") == "create":
            names = [op.get("handle")]
        elif op.get("type") == "plc_operation" and isinstance(op.get("alsoKnownAs"), list):
            names = [a.removeprefix("at://") for a in op["alsoKnownAs"] if isinstance(a, str) and a.startswith("at://")]
        else:
            continue
        handle = next((n.lower() for n in names if isinstance(n, str) and DOMAIN_RE.fullmatch(n.lower())), None)
        if handle and (not history or history[-1]["handle"] != handle):
            history.append({"handle": handle, "since": str(entry.get("createdAt") or "")[:10] or None})
    return history


async def plc_history(client: httpx.AsyncClient, did: str) -> dict:
    """{"handle_history": [...]} ou {"plc_error": ...} ; rien pour un did:web (pas de journal PLC)."""
    if not PLC_DID.fullmatch(did):
        return {}
    try:
        response = await get_with_retry(client, f"{PLC}/{did}/log/audit", timeout=6, follow_redirects=False,
                                        headers={"Accept": "application/json", "User-Agent": PANDITE_UA})
        response.raise_for_status()
        log = response.json()
        if not isinstance(log, list):
            raise ValueError("journal PLC inattendu")
    except httpx.HTTPStatusError as exc:
        return {"plc_error": f"journal PLC : HTTP {exc.response.status_code}"}
    except (httpx.HTTPError, ValueError) as exc:
        return {"plc_error": f"journal PLC : {type(exc).__name__}"}
    return {"handle_history": handle_history(log)}


def former_handle_pivots(history: list[dict], current: str) -> list[Pivot]:
    """Anciens pseudos *.bsky.social proposés (jamais relancés d'office)."""
    out = []
    for item in history:
        handle = item["handle"]
        label = handle.removesuffix(".bsky.social")
        if handle != current and handle.endswith(".bsky.social") and LABEL.fullmatch(label):
            out.append(Pivot(type=InputType.USERNAME, value=label, strong=False,
                             source=f"Bluesky : ancien pseudo de {current} (journal PLC)"))
    return out


@module(name="bluesky", inputs={InputType.USERNAME}, timeout=24,
        description="Profil public Bluesky et anciens pseudos (journal PLC)")
async def run(query: Query, client: httpx.AsyncClient) -> list[Result]:
    username = query.value.lower()
    handle = f"{username}.bsky.social" if LABEL.fullmatch(username) else username
    base = dict(module="bluesky", platform="Bluesky", domain="bsky.app")
    if not DOMAIN_RE.fullmatch(handle):
        return [Result(**base, exists=False)]

    try:
        response = await get_with_retry(client, API, params={"actor": handle}, timeout=7,
                                        headers={"User-Agent": PANDITE_UA}, follow_redirects=False)
        profile = response.json() if response.status_code in (200, 400) else None
    except httpx.HTTPError as exc:
        return [Result(**base, exists=None, error=f"AppView Bluesky : {type(exc).__name__}")]
    except ValueError:
        profile = None

    if isinstance(profile, dict):
        if (response.status_code == 400 and profile.get("error") == "InvalidRequest"
                and profile.get("message") == "Profile not found"):
            return [Result(**base, exists=False)]
        did = profile.get("did")
        if (response.status_code == 200 and profile.get("handle") == handle
                and isinstance(did, str) and did.startswith("did:")):
            data = {"username": username, "handle": handle, "did": did, "created": profile.get("createdAt"),
                    "followers_count": profile.get("followersCount"), "avatar": profile.get("avatar"),
                    "full_name": profile.get("displayName")}
            plc = await plc_history(client, did)
            history = plc.pop("handle_history", [])
            if history:
                data["handle_history"] = history
                data["former_handles"] = [h["handle"] for h in history if h["handle"] != handle] or None
            data.update(plc)
            return [Result(**base, exists=True, url=f"https://bsky.app/profile/{handle}",
                           data={k: v for k, v in data.items() if v is not None},
                           pivots=former_handle_pivots(history, handle))]
    return [Result(**base, exists=None, error=f"Réponse AppView Bluesky inattendue (HTTP {response.status_code})")]

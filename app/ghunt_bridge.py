"""Connexion GHunt non interactive. Exécuté avec le Python de l'environnement GHunt (.venv-ghunt, Python 3.12).

Usage : python ghunt_bridge.py login          (jeton lu sur l'entrée standard)
        python ghunt_bridge.py email <adresse> (session lue sur l'entrée standard)

Le jeton accepté est soit le code base64 de l'extension GHunt Companion, soit le cookie
`oauth_token` brut (commence par « oauth2_4/ »). Sortie : une ligne JSON {"ok": ..., ...}.
Ce fichier n'importe rien de l'application : il tourne dans un autre environnement Python.
"""
from __future__ import annotations

import asyncio
import base64
import binascii
import json
import sys
from urllib.parse import quote


def extract_oauth_token(raw: str) -> str:
    raw = raw.strip().strip('"\' ')
    if raw.startswith("oauth2_4/"):
        return raw
    try:
        data = json.loads(base64.b64decode(raw, validate=True))
    except (binascii.Error, ValueError, UnicodeDecodeError):
        raise ValueError("ni un code GHunt Companion (base64) ni un jeton commençant par oauth2_4/")
    token = data.get("oauth_token") if isinstance(data, dict) else None
    if not token:
        raise ValueError("le code GHunt Companion ne contient pas de oauth_token (êtes-vous connecté à Google ?)")
    return token


def memory_credentials(raw: str):
    """Redirige le stockage de GHunt vers le flux du processus parent."""
    from ghunt.errors import GHuntInvalidSession
    from ghunt.objects.base import GHuntCreds

    def load(creds, silent=False):
        try:
            data = json.loads(base64.b64decode(raw))
            creds.cookies = data["cookies"]
            creds.osids = data["osids"]
            creds.android.master_token = data["android"]["master_token"]
            creds.android.authorization_tokens = data["android"]["authorization_tokens"]
            if not creds.are_creds_loaded():
                raise ValueError
        except (ValueError, KeyError, TypeError) as exc:
            raise GHuntInvalidSession("Session GHunt invalide.") from exc

    def save(creds, silent=False):
        nonlocal raw
        data = {"cookies": creds.cookies, "osids": creds.osids, "android": {
            "master_token": creds.android.master_token,
            "authorization_tokens": creds.android.authorization_tokens,
        }}
        raw = base64.b64encode(json.dumps(data).encode()).decode()

    GHuntCreds.load_creds = load
    GHuntCreds.save_creds = save
    return lambda: raw


async def login(oauth_token: str) -> dict:
    from ghunt.helpers import auth
    from ghunt.helpers.utils import get_httpx_client
    from ghunt.objects.base import GHuntCreds

    client = get_httpx_client()
    try:
        master_token, _services, owner_email, owner_name = await auth.android_master_auth(client, oauth_token)
        creds = GHuntCreds()
        creds.android.master_token = master_token
        creds.android.authorization_tokens = {}
        creds.cookies = {"a": "a"}  # valeurs factices remplacées par gen_cookies_and_osids (comme `ghunt login`)
        creds.osids = {"a": "a"}
        await auth.gen_cookies_and_osids(client, creds)
        creds.save_creds(silent=True)
    finally:
        await client.aclose()
    return {"ok": True, "email": owner_email, "name": owner_name}


def _iso(dt) -> str | None:
    return dt.isoformat() if hasattr(dt, "isoformat") else (dt or None)


def _keep_all_day_dates() -> None:
    """GHunt ne lit que `dateTime` : les événements « toute la journée » (champ `date`) perdaient leur date."""
    from ghunt.parsers.calendar import CalendarTime

    if getattr(CalendarTime, "_osint_patched", False):
        return
    original = CalendarTime._scrape

    def _scrape(self, time_data):
        original(self, time_data)
        self.date = time_data.get("date")

    CalendarTime._scrape = _scrape
    CalendarTime._osint_patched = True


def _event_line(e) -> str:
    """« 2026-12-05 · Journée avec les copains ! · Lyon »."""
    when = _iso(e.start.date_time) or getattr(e.start, "date", None) or "date inconnue"
    return " · ".join(x for x in (when, e.summary or "(sans titre)", e.location or None) if x)


async def email(address: str) -> dict:
    """Recherche GHunt par email, partie par partie : une partie cassée côté Google (ex. Maps,
    qui ne renvoie plus de JSON) ne fait pas perdre les autres, contrairement à `ghunt email`."""
    from ghunt.apis.peoplepa import PeoplePaHttp
    from ghunt.errors import GHuntInvalidSession
    from ghunt.helpers import auth, gmaps, playgames
    from ghunt.helpers import calendar as gcalendar
    from ghunt.helpers.utils import get_httpx_client

    _keep_all_day_dates()
    client = get_httpx_client()
    errors: dict[str, str] = {}

    async def part(name, coro):
        try:
            return await coro
        except Exception as e:
            errors[name] = f"{type(e).__name__}: {e}"[:200]
            return None

    try:
        try:
            creds = await auth.load_and_auth(client, help=False)
        except GHuntInvalidSession as e:
            return {"status": "session_invalid", "error": str(e)}

        found, target = await PeoplePaHttp(creds).people_lookup(client, address, params_template="max_details")
        if not found:
            return {"status": "not_found"}
        c = "PROFILE"
        if c not in target.sourceIds:
            return {"status": "not_public"}  # connu de Google (ex. contact) mais sans compte public

        def photo(container):
            p = container[c] if c in container else None
            return p.url if p and not p.isDefault else None

        gaia = target.personId
        dyn = target.extendedData.dynamiteData
        data = {
            "gaia_id": gaia,
            "name": target.names[c].fullname if c in target.names else None,
            "profile_photo": photo(target.profilePhotos),
            "cover_photo": photo(target.coverPhotos),
            "last_profile_edit": _iso(target.sourceIds[c].lastUpdated),
            "user_types": list(target.profileInfos[c].userTypes) if c in target.profileInfos else [],
            "google_services": list(target.inAppReachability[c].apps) if c in target.inAppReachability else [],
            "entity_type": dyn.entityType or None,
            "customer_id": dyn.customerId or None,  # présent = compte Google Workspace d'une organisation
            "maps_reviews": f"https://www.google.com/maps/contrib/{gaia}/reviews",
            "maps_photos": f"https://www.google.com/maps/contrib/{gaia}/photos",
        }

        players = await part("play_games", playgames.search_player(creds, client, address))
        if players:
            data["play_games"] = {"name": players[0].name, "id": players[0].id, "avatar": players[0].avatar_url}

        maps = await part("maps", gmaps.get_reviews(client, gaia))
        if maps:
            err, stats = maps
            data["maps_stats"] = {k: v for k, v in (stats or {}).items() if v} or None
            if err == "failed":
                errors["maps"] = "Google a bloqué la requête (captcha)"

        cal = await part("calendar", gcalendar.fetch_all(creds, client, address))
        if cal:
            cal_found, _calendar, events = cal
            data["public_calendar"] = bool(cal_found)
            if cal_found:  # vue publique de l'agenda, ouvrable sans compte
                data["calendar_url"] = f"https://calendar.google.com/calendar/embed?src={quote(address)}"
            if cal_found and events:
                data["calendar_events"] = [_event_line(e) for e in events.items[:10]]
        return {"status": "found", "data": data, "errors": errors}
    finally:
        await client.aclose()


async def email_with_retry(address: str, attempts: int = 2) -> dict:
    """Une coupure réseau passagère vers Google (ConnectTimeout constaté le 2026-11-30) : on retente une fois."""
    import httpx

    for attempt in range(attempts):
        try:
            return await email(address)
        except httpx.TransportError as e:
            if attempt == attempts - 1:
                return {"status": "error", "error": f"Google injoignable ({type(e).__name__}), réessayez dans un instant"}
            await asyncio.sleep(2)
    raise AssertionError("inaccessible")


def main() -> None:
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if (cmd, len(sys.argv)) not in (("login", 2), ("email", 3)):
        print(json.dumps({"ok": False, "error": "usage : ghunt_bridge.py login | email <adresse>"}))
        sys.exit(2)
    try:
        if cmd == "login":
            token = extract_oauth_token(sys.stdin.read())
            credentials = memory_credentials("")
            result = asyncio.run(login(token))
        else:
            credentials = memory_credentials(sys.stdin.read())
            result = asyncio.run(email_with_retry(sys.argv[2]))
        if credentials():
            result["_credentials"] = credentials()
    except ValueError as e:
        result = {"ok": False, "status": "error", "error": str(e)}
    except Exception as e:  # erreurs GHunt / Google : renvoyées telles quelles à l'interface
        result = {"ok": False, "status": "error", "error": f"{type(e).__name__}: {e}"}
    print(json.dumps(result, default=str))


if __name__ == "__main__":
    main()

"""Email -> clé PGP publiée sur keys.openpgp.org (VKS, gratuit, sans clé), puis Keybase par empreinte.

keys.openpgp.org ne publie une adresse dans une clé qu'après un clic de vérification envoyé à cette adresse :
le lien adresse <-> clé est prouvé par le serveur (source directe). La clé donne :
- le nom de l'UID (déclaratif) ;
- les autres adresses vérifiées de la même clé -> Pivot(EMAIL, strong=True) ;
- la date de création de la clé (ancienneté de l'identité, pas forcément du compte mail) et l'empreinte.
Avec l'empreinte, Keybase (lookup.json?key_fingerprint=) renvoie le compte qui a signé avec cette clé et
ses preuves : lien cryptographique, donc pivots forts.
Limite documentée (keys.openpgp.org/about/api) : 1 recherche par email et par minute -> quota serveur
store.take_quota("openpgp_email", 1, 60), réponses (et absences) en cache 7 jours.
Testé le 2026-12-01 : security@python.org -> « Python Security Response Team », clé RSA de 2010,
empreinte F314 452F E3F9 BF87 0435 7732 D273 E0FF D067 453C ; security@debian.org -> 404 (aucune clé).
"""
from __future__ import annotations

from urllib.parse import quote

import httpx

from app.core import pgp, store
from app.core.http import PANDITE_UA, get_with_retry
from app.core.models import InputType, Pivot, Query, Result
from app.core.registry import module
from app.modules import keybase

VKS = "https://keys.openpgp.org/vks/v1/by-email/{email}"
SEARCH = "https://keys.openpgp.org/search?q={email}"
HEADERS = {"Accept": "application/pgp-keys", "User-Agent": PANDITE_UA}
CACHE_TTL = 7 * 24 * 3600
QUOTA = ("openpgp_email", 1, 60)
MAX_KEYBASE_LOOKUPS = 2


async def fetch(email: str, client: httpx.AsyncClient) -> dict:
    """{"status": 200, "armor": …} | {"status": 404} | {"status": "quota"} | {"status": "error", "error": …}."""
    cached = await store.cache_get("pgp_keys", email)
    if cached is not None:
        return cached
    if not await store.take_quota(*QUOTA):
        return {"status": "quota"}
    try:
        r = await get_with_retry(client, VKS.format(email=quote(email, safe="")), timeout=15, headers=HEADERS)
    except httpx.HTTPError as e:
        return {"status": "error", "error": f"keys.openpgp.org injoignable ({type(e).__name__})"}
    if r.status_code == 404:
        out: dict = {"status": 404}
    elif r.status_code == 429:
        return {"status": "quota"}
    elif r.status_code != 200:
        return {"status": "error", "error": f"keys.openpgp.org : HTTP {r.status_code}"}
    else:
        out = {"status": 200, "armor": r.text}
    await store.cache_set("pgp_keys", email, out, CACHE_TTL)
    return out


def key_data(key: pgp.PgpKey, email: str) -> dict:
    others = [e for e in key.emails if e != email]
    data = {
        "name": key.names[0] if key.names else None,
        "other_names": key.names[1:],
        "user_ids": key.user_ids,
        "other_verified_emails": others,
        "created": key.created.date().isoformat(),
        "algorithm": key.algorithm,
        "fingerprint": pgp.format_fingerprint(key.fingerprint),
        "subkeys": key.subkeys,
        "revoked": key.revoked or None,
        "note": "adresses vérifiées par keys.openpgp.org ; nom déclaré par le titulaire ; "
                "date de la clé, pas forcément du compte mail",
    }
    return {k: v for k, v in data.items() if v not in (None, [])}


def key_pivots(key: pgp.PgpKey, email: str) -> list[Pivot]:
    return [Pivot(type=InputType.EMAIL, value=e, strong=True,
                  source="Clé PGP : autre adresse vérifiée de la même clé (keys.openpgp.org)")
            for e in key.emails if e != email]


def relevant_keys(keys: list[pgp.PgpKey], email: str) -> list[pgp.PgpKey]:
    """Les clés qui portent bien l'adresse cherchée (le serveur ne renvoie normalement que celles-là)."""
    return [k for k in keys if email in k.emails] or keys


@module(name="pgp_keys", inputs={InputType.EMAIL}, timeout=30,
        description="Clé PGP vérifiée (keys.openpgp.org) : nom, autres adresses, date, empreinte, Keybase")
async def run(query: Query, client: httpx.AsyncClient) -> list[Result]:
    email = query.value.lower()
    base = dict(module="pgp_keys", platform="Clé PGP vérifiée", domain="keys.openpgp.org",
                url=SEARCH.format(email=quote(email, safe="")), evidence_url=VKS.format(email=quote(email, safe="")))
    got = await fetch(email, client)
    if got["status"] == "quota":
        return [Result(**base, exists=None, status_detail="quota",
                       error="quota keys.openpgp.org (1 recherche par minute) : réessayez dans une minute")]
    if got["status"] == "error":
        return [Result(**base, exists=None, error=got["error"])]
    if got["status"] == 404:
        return [Result(**base, exists=False)]
    try:
        keys = relevant_keys(pgp.parse_armored(got["armor"]), email)
    except pgp.PgpError as e:
        return [Result(**base, exists=None, error=f"clé illisible : {e}")]
    # les autres adresses vérifiées seront relancées en pivot : la même clé est mise en cache pour elles,
    # sinon le quota de 1 recherche par minute les ferait finir en « quota »
    for other in {e for k in keys for e in k.emails} - {email}:
        if await store.cache_get("pgp_keys", other) is None:
            await store.cache_set("pgp_keys", other, {"status": 200, "armor": got["armor"]}, CACHE_TTL)

    out: list[Result] = []
    for key in keys:
        out.append(Result(**base, exists=True, data=key_data(key, email), pivots=key_pivots(key, email)))
    for key in [k for k in keys if email in k.emails and not k.revoked][:MAX_KEYBASE_LOOKUPS]:
        user = await keybase.lookup(client, key_fingerprint=key.fingerprint.lower())
        if not user or key.fingerprint.upper() not in keybase.fingerprints(user):
            continue
        kb = (user.get("basics") or {}).get("username")
        extra = [Pivot(type=InputType.USERNAME, value=kb, strong=True, domain="keybase.io",
                       source="Clé PGP : compte Keybase de la même empreinte")] if kb else []
        results = keybase.user_results(user, "pgp_keys", extra, source_prefix="Clé PGP -> Keybase")
        results[0].data["found_by"] = f"empreinte de la clé PGP {pgp.format_fingerprint(key.fingerprint)}"
        out += results
    return out

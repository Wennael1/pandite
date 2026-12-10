"""Pseudo -> compte Keybase et ses preuves d'identité (API publique lookup.json, sans clé).

Une preuve Keybase est un message signé par la clé du compte et publié sur l'autre plateforme
(tweet, gist GitHub, enregistrement DNS…) : le lien pseudo Keybase <-> compte X est cryptographique.
- seules les preuves en état OK (proof_state=1) comptent ; révoquées, supprimées ou cassées sont ignorées ;
- chaque preuve OK donne un compte trouvé (data.proof_url) et un Pivot(USERNAME, strong, domain=plateforme) ;
- les preuves de site web / DNS (nametag = domaine) sont données en information, sans pivot de pseudo ;
- nom complet, bio, localisation : déclarés par la personne.
Le service est figé depuis le rachat par Zoom (2020) mais l'API répond toujours.
Testé le 2026-12-01 : « coinbase » -> preuve twitter:coinbase (state 1) ; « torproject » -> compte sans
preuve ; pseudo inexistant -> {"them": [null]} ; pseudo avec un point -> INPUT_ERROR (« bad list value »).
Recherche par empreinte (key_fingerprint=) testée le même jour : l'empreinte de coinbase renvoie le
compte, une empreinte inconnue renvoie {"them": []}. Elle sert à pgp_keys.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from urllib.parse import urlsplit

import httpx

from app.core import pgp, store
from app.core.http import PANDITE_UA, get_with_retry
from app.core.models import InputType, Pivot, Query, Result
from app.core.registry import module

API = "https://keybase.io/_/api/1.0/user/lookup.json"
FIELDS = "basics,profile,proofs_summary,public_keys"
HEADERS = {"Accept": "application/json", "User-Agent": PANDITE_UA}
CACHE_TTL = 7 * 24 * 3600
USERNAME_RE = re.compile(r"^[A-Za-z0-9_]{2,16}$")
PROOF_OK = 1
# preuves dont le nametag est un domaine (site web, DNS) : pas un pseudo
WEB_PROOFS = {"generic_web_site", "dns", "web"}
PROOF_DOMAINS = {"twitter": "x.com", "github": "github.com", "reddit": "reddit.com",
                 "hackernews": "news.ycombinator.com", "facebook": "facebook.com", "coinbase": "coinbase.com"}
PROOF_NAMES = {"twitter": "X (Twitter)", "github": "GitHub", "reddit": "Reddit", "hackernews": "Hacker News",
               "facebook": "Facebook", "coinbase": "Coinbase"}


async def lookup(client: httpx.AsyncClient, **params: str) -> dict | None:
    """Fiche Keybase (usernames= ou key_fingerprint=) ; {} = aucun compte ; None = API injoignable."""
    key = "&".join(f"{k}={v}" for k, v in sorted(params.items()))
    cached = await store.cache_get("keybase", key)
    if cached is not None:
        return cached
    try:
        r = await get_with_retry(client, API, timeout=12, headers=HEADERS, params={**params, "fields": FIELDS})
    except httpx.HTTPError:
        return None
    if r.status_code != 200:
        return None
    try:
        d = r.json()
    except ValueError:
        return None
    status = d.get("status") or {}
    if status.get("code") == 100:  # INPUT_ERROR : pseudo impossible sur Keybase
        user: dict = {}
    elif status.get("code") != 0:
        return None
    else:
        them = d.get("them") or []
        user = slim(them[0]) if them and isinstance(them[0], dict) else {}
    await store.cache_set("keybase", key, user, CACHE_TTL)
    return user


def slim(user: dict) -> dict:
    """Garde le nécessaire : les clés armurées sont réduites à leurs empreintes (cache léger)."""
    keys = user.get("public_keys") or {}
    fprs: list[str] = []
    primary = (keys.get("primary") or {}).get("key_fingerprint")
    if primary:
        fprs.append(primary.upper())
    for bundle in keys.get("pgp_public_keys") or []:
        try:
            fprs += [k.fingerprint for k in pgp.parse_armored(bundle) if k.fingerprint not in fprs]
        except (pgp.PgpError, TypeError):
            continue
    return {"basics": user.get("basics") or {}, "profile": user.get("profile") or {},
            "proofs_summary": {"all": (user.get("proofs_summary") or {}).get("all") or []},
            "fingerprints": fprs}


def proof_domain(p: dict) -> str | None:
    t = (p.get("proof_type") or "").lower()
    if t in PROOF_DOMAINS:
        return PROOF_DOMAINS[t]
    host = urlsplit(p.get("service_url") or "").hostname
    if host:
        return host.removeprefix("www.")
    return t if "." in t else None  # services génériques : proof_type = domaine (ex. mastodon.social)


def valid_proofs(user: dict) -> list[dict]:
    """Preuves en état OK seulement (révoquées, supprimées, en échec : ignorées)."""
    return [p for p in ((user.get("proofs_summary") or {}).get("all") or [])
            if p.get("state") == PROOF_OK and p.get("nametag")]


def ignored_proofs(user: dict) -> int:
    return len((user.get("proofs_summary") or {}).get("all") or []) - len(valid_proofs(user))


def account_proofs(user: dict) -> list[dict]:
    return [p for p in valid_proofs(user) if (p.get("proof_type") or "").lower() not in WEB_PROOFS]


def web_proofs(user: dict) -> list[str]:
    return [p["nametag"] for p in valid_proofs(user) if (p.get("proof_type") or "").lower() in WEB_PROOFS]


def fingerprints(user: dict) -> list[str]:
    return list(user.get("fingerprints") or [])


def parse(user: dict) -> dict:
    basics, profile = user.get("basics") or {}, user.get("profile") or {}
    ctime = basics.get("ctime")
    data = {
        "username": basics.get("username_cased") or basics.get("username"),
        "full_name": profile.get("full_name") or None,
        "bio": profile.get("bio") or None,
        "location": profile.get("location") or None,
        "created": datetime.fromtimestamp(ctime, tz=timezone.utc).date().isoformat() if ctime else None,
        "proofs": [f"{p.get('proof_type')}: {p['nametag']}" for p in account_proofs(user)],
        "web_sites": web_proofs(user),
        "pgp_fingerprints": [fp for fp in fingerprints(user) if len(fp) == 40],
        "ignored_proofs": ignored_proofs(user),
    }
    return {k: v for k, v in data.items() if v not in (None, [], 0)}


def pivots(user: dict, source_prefix: str = "Keybase") -> list[Pivot]:
    return [Pivot(type=InputType.USERNAME, value=p["nametag"].lstrip("@"), strong=True, domain=proof_domain(p),
                  source=f"{source_prefix} : preuve signée {p.get('proof_type')}")
            for p in account_proofs(user) if proof_domain(p)]


def proof_results(user: dict, module_name: str = "keybase") -> list[Result]:
    """Un compte trouvé par preuve OK : le compte a été prouvé par la clé du compte Keybase."""
    basics = user.get("basics") or {}
    kb = basics.get("username") or basics.get("username_cased")
    out = []
    for p in account_proofs(user):
        t = (p.get("proof_type") or "").lower()
        out.append(Result(module=module_name, platform=PROOF_NAMES.get(t, t or "?"), exists=True,
                          url=p.get("service_url"), domain=proof_domain(p),
                          evidence_url=p.get("proof_url") or p.get("human_url"),
                          data={"username": p["nametag"].lstrip("@"), "proof_url": p.get("proof_url") or p.get("human_url"),
                                "source": f"preuve signée du compte Keybase {kb}", "keybase_proof": True, "keybase_username": kb}))
    return out


def user_results(user: dict, module_name: str, extra_pivots: list[Pivot] | None = None,
                 source_prefix: str = "Keybase") -> list[Result]:
    kb = (user.get("basics") or {}).get("username")
    main = Result(module=module_name, platform="Keybase", domain="keybase.io", exists=True,
                  url=f"https://keybase.io/{kb}", data=parse(user),
                  evidence_url=str(httpx.URL(API, params={"usernames": kb, "fields": FIELDS})) if kb else None,
                  pivots=(extra_pivots or []) + pivots(user, source_prefix))
    return [main, *proof_results(user, module_name)]


@module(name="keybase", inputs={InputType.USERNAME}, timeout=20,
        description="Compte Keybase et ses preuves signées (X, GitHub, Reddit, Hacker News, sites)")
async def run(query: Query, client: httpx.AsyncClient) -> list[Result]:
    base = dict(module="keybase", platform="Keybase", domain="keybase.io")
    name = query.value.strip().lstrip("@")
    if not USERNAME_RE.match(name):
        return [Result(**base, exists=False, data={"note": "pseudo impossible sur Keybase (2 à 16 caractères a-z, 0-9, _)"})]
    user = await lookup(client, usernames=name.lower())
    if user is None:
        return [Result(**base, exists=None, error="Keybase injoignable")]
    if not user:
        return [Result(**base, exists=False, url=f"https://keybase.io/{name.lower()}")]
    return user_results(user, "keybase")

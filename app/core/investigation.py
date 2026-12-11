"""Enquête complète : 1re vague, relance des pivots, puis confirmation croisée.

1. Les modules du type d'entrée tournent (vague 1).
2. Les identifiants découverts (pivots : pseudos des comptes liés, etc.) sont relancés sur les
   modules de pseudo (vague 2), au plus MAX_PIVOTS, les plus fiables d'abord.
3. Les sources directes et recoupements déterminent le niveau de chaque compte.
   Les pivots faibles sont proposés. Une signature lie un compte à un profil
   Keybase et sa portée dépend du rattachement de ce profil à la cible.
"""
from __future__ import annotations

import asyncio
import hashlib
import itertools
import re
from uuid import uuid4
from collections.abc import Sequence, Set
from contextlib import aclosing
from dataclasses import dataclass, field
from typing import AsyncIterator
from urllib.parse import unquote, urlsplit

import httpx

from app.core import store
from app.core.avatars import AvatarHash, avatar_url, fingerprint_urls
from app.core.domains import registrable_domain
from app.core.inputs import parse_input
from app.core.models import InputType, Pivot, Query, Result
from app.core.observations import observation_key
from app.core.registry import ModuleSpec, modules_for
from app.core.runner import iter_modules
from app.core.status import INFO_MODULES, LINK_MODULES, annotate
from app.core.tasks import cancel_and_wait

MAX_PIVOTS = 4
MAX_HOPS = 2  # relances de relances : 2 sauts au plus
MAX_PIVOTS_LATER_HOPS = 3
# le service répond directement pour l'email cherché : pas besoin d'une 2e source
DIRECT_MODULES = {"ghunt", "github_email", "pgp_keys"}
# sources qui testent l'email lui-même (et non un pseudo)
EMAIL_LINKED = {"user_scanner", "ghunt", "lastpass", "gravatar", "github_email", "xposedornot", "pgp_keys"}
# modules d'infrastructure ou d'information : pas des comptes, pas de confirmation
NOT_ACCOUNTS = INFO_MODULES | LINK_MODULES
# débuts d'adresse trop génériques pour être un pseudo personnel
GENERIC_LOCAL_PARTS = {"contact", "info", "admin", "test", "hello", "support", "noreply", "no-reply", "mail",
                       "bonjour", "service", "sales", "office", "team", "webmaster", "postmaster"}
LOCAL_PART_RE = re.compile(r"^[A-Za-z0-9._-]{5,40}$")
# même plateforme sous deux noms
DOMAIN_ALIASES = {"twitter.com": "x.com", "bsky.social": "bsky.app", "youtu.be": "youtube.com", "fb.com": "facebook.com",
                  "twitchtracker.com": "twitch.tv"}
# hébergements partagés : chaque sous-domaine est un site différent (foo.github.io et bar.github.io)
SHARED_HOSTING = ("github.io", "gitlab.io", "blogspot.com", "wordpress.com", "netlify.app", "vercel.app",
                  "pages.dev", "neocities.org", "tumblr.com", "substack.com")
CONFIRMED, PROBABLE, POSSIBLE = "confirmé", "probable", "possible"
UNCORROBORATED = "non corroboré"  # fuite seule : pas un compte, reste dans la fiche XposedOrNot
# sources dont l'échec fait perdre des pivots : signalées comme « enquête incomplète »
PIVOT_PRODUCERS = {"gravatar", "ghunt", "pgp_keys", "keybase"}


@dataclass
class Event:
    kind: str  # "module" | "pivots" | "confirm"
    payload: dict = field(default_factory=dict)


def base_domain(host: str | None) -> str | None:
    """« www.github.com » / « gist.github.com » -> « github.com » ; « bbc.co.uk » reste ;
    « twitter.com » -> « x.com » ; « foo.github.io » reste « foo.github.io »."""
    if not host:
        return None
    host = host.lower().rstrip(".").removeprefix("www.")
    host = DOMAIN_ALIASES.get(host, host)
    for suffix in SHARED_HOSTING:
        if host.endswith("." + suffix):
            return host
    base = registrable_domain(host)
    return DOMAIN_ALIASES.get(base, base)


def result_domain(r: Result) -> str | None:
    return base_domain(r.domain or (urlsplit(r.url).hostname if r.url else None))


def email_local_pivot(query: Query) -> Pivot | None:
    """Début de l'adresse comme pseudo possible : simple supposition (strong=False)."""
    if query.type is not InputType.EMAIL:
        return None
    local = query.value.split("@", 1)[0].split("+", 1)[0]
    if local.lower() in GENERIC_LOCAL_PARTS or not LOCAL_PART_RE.match(local):
        return None
    return Pivot(type=InputType.USERNAME, value=local, source="début de l'adresse email", strong=False)


def collect_pivots(query: Query, results: list[Result], limit: int = MAX_PIVOTS,
                   *, confirmed_profiles: Set[str] = frozenset()) -> list[Pivot]:
    found = [p for r in results if r.exists for p in r.pivots
             if p.type is InputType.USERNAME and p.strong]
    found.extend(p.model_copy(update={"strong": True})
                 for r in results if r.exists and r.data.get("_id") in confirmed_profiles
                 for p in r.pivots if p.type is InputType.USERNAME and p.profile_link)
    seen = {query.value.lower()} if query.type is InputType.USERNAME else set()
    unique: list[Pivot] = []
    for p in found:
        key = p.value.lower()
        if key not in seen:
            seen.add(key)
            unique.append(p)
    return unique[:limit]


def proposed_pivots(query: Query, results: list[Result], *, launched: Sequence[Pivot] = ()) -> list[Pivot]:
    established = {(p.type, p.value.casefold()) for r in results if r.exists for p in r.pivots if p.strong}
    seen = established | {(query.type, query.value.casefold())} | {(p.type, p.value.casefold()) for p in launched}
    candidates = [p for r in results if r.exists for p in r.pivots if not p.strong]
    if local := email_local_pivot(query):
        candidates.append(local)
    proposed = []
    for p in candidates:
        key = (p.type, p.value.casefold())
        # un identifiant interne (uid, id numérique) ne se recherche pas : il reste sur sa carte
        if key not in seen and p.type != "id":
            try:
                parse_input(p.value, p.type)
            except ValueError:
                continue
            seen.add(key)
            proposed.append(p)
    return proposed


MAX_EMAIL_PIVOTS = 2
# modules d'infrastructure du domaine : sans intérêt pour un email découvert en cours de route
EMAIL_WAVE_EXCLUDED = {"dns_mx", "crtsh", "email_policy"}


def collect_email_pivots(query: Query, results: list[Result], limit: int = 2) -> list[Pivot]:
    """Emails publiés par la personne (bio, page archivée…) : relancés sur le parcours email.
    Seulement des pivots forts : une adresse devinée n'est jamais relancée."""
    seen = {query.value.lower()} if query.type is InputType.EMAIL else set()
    out: list[Pivot] = []
    for r in results:
        if not r.exists:
            continue
        for p in r.pivots:
            if p.type is InputType.EMAIL and p.strong and p.value.lower() not in seen:
                seen.add(p.value.lower())
                out.append(p)
    return out[:limit]


def _username(r: Result) -> str | None:
    u = r.data.get("username")
    return u.lower().lstrip("@") if isinstance(u, str) and u else None


def base_module(r: Result) -> str:
    return r.module.split("·")[0].strip()


def is_account(r: Result) -> bool:
    return (bool(r.exists) and base_module(r) not in NOT_ACCOUNTS and r.data.get("kind") != "search_link"
            and r.category in (None, "account"))


def _declared_for_site(r: Result) -> bool:
    return bool(r.data.get("_origin") == "pivot" and r.data.get("_pivot_strong")
                and r.data.get("_pivot_domain") and base_domain(r.data["_pivot_domain"]) == result_domain(r))


def _keybase_profile_attached(r: Result) -> bool:
    if r.data.get("keybase_proof") or result_domain(r) != "keybase.io" or not _username(r):
        return False
    if base_module(r) == "pgp_keys" and r.data.get("_origin") == "email":
        return bool(r.data.get("found_by"))
    if base_module(r) != "keybase":
        return False
    value = r.data.get("_lookup_username")
    return bool(value and _username(r) == value.lower().lstrip("@")
                and (r.data.get("_origin") == "username" or _declared_for_site(r)))


def _availability_only(r: Result) -> bool:
    return base_module(r) in {"user_scanner", "lastpass"} or r.availability is not None or bool(r.data.get("_availability_only"))


def _primary_sources(r: Result) -> set[tuple[str, str]]:
    sources = set()
    for kind, url in (("profile", r.url), ("endpoint", r.evidence_url)):
        if not url:
            continue
        try:
            parsed = urlsplit(url)
            host = (parsed.hostname or "").rstrip(".").removeprefix("www.")
            if not host:
                continue
            host = DOMAIN_ALIASES.get(host, host)
            path = unquote(parsed.path).rstrip("/")
            # Les sondes API et les pages du service publient le même profil.
            if kind == "endpoint":
                sources.add(("endpoint", host))
            if kind == "profile":
                if host in {"gitlab.com", "codeberg.org", "github.com"}:
                    path = path.lower()
                sources.add(("profile", host + path))
        except ValueError:
            continue
    return sources


def email_gravatar_hashes(query: Query) -> frozenset[str]:
    """Empreintes Gravatar (MD5 et SHA-256) de l'email cherché."""
    if query.type is not InputType.EMAIL:
        return frozenset()
    email = query.value.strip().lower().encode()
    return frozenset({hashlib.md5(email).hexdigest(), hashlib.sha256(email).hexdigest()})


def confirm(results: list[Result], avatar_hashes: dict[str, AvatarHash] | None = None,
            email_hashes: Set[str] = frozenset()) -> dict[str, dict]:
    """id du résultat -> {"level": confirmé|probable|possible, "reason": texte}.

    email_hashes : empreintes Gravatar de l'email cherché ; un compte dont l'URL Gravatar
    (data.gravatar_hash, ex. Docker Hub) porte la même empreinte a été créé avec cet email."""
    accounts = [r for r in results if is_account(r)]
    primary = {id(r): _primary_sources(r) for r in accounts}
    out: dict[str, dict] = {}

    def set_(r: Result, level: str, reason: str) -> None:
        out[r.data["_id"]] = {"level": level, "reason": reason}

    attached_keybase = {_username(r) for r in accounts if _keybase_profile_attached(r)}
    # Sources directes et rattachement à la plateforme où le pseudo a été déclaré.
    for r in accounts:
        mod, origin = base_module(r), r.data.get("_origin")
        if r.data.get("gravatar_hash") and r.data["gravatar_hash"].lower() in email_hashes:
            set_(r, CONFIRMED, "l'avatar Gravatar du compte est calculé à partir de l'email cherché")
        elif origin == "pivot" and not r.data.get("_pivot_strong"):
            set_(r, POSSIBLE, "pseudo proposé : rattachement à vérifier")
        elif mod in {"user_scanner", "lastpass"}:
            continue  # même en relance, le test de disponibilité doit être recoupé
        elif r.data.get("keybase_proof"):
            kb = str(r.data.get("keybase_username") or "").lower()
            if kb in attached_keybase and result_domain(r) and _username(r):
                set_(r, CONFIRMED, "preuve signée par le profil Keybase rattaché à la cible")
            else:
                set_(r, POSSIBLE, "preuve signée par un profil Keybase dont le rattachement reste à vérifier")
        elif mod == "gravatar" and r.data.get("verified_by_gravatar") is not True:
            level = PROBABLE if r.data.get("verified_by_gravatar") is False else POSSIBLE
            set_(r, level, "profil ou compte déclaré sur Gravatar, sans vérification du compte")
        elif origin == "email" and (mod in DIRECT_MODULES or mod == "gravatar"):
            set_(r, CONFIRMED, f"source directe pour l'email ({mod})")
        elif origin == "pivot" and r.data.get("_pivot_type") == "email" and (mod in DIRECT_MODULES or mod == "gravatar"):
            set_(r, PROBABLE, f"source directe pour un email publié ({r.data.get('_pivot_source')})")
        elif _declared_for_site(r) and not _availability_only(r):
            set_(r, CONFIRMED, f"pseudo déclaré pour cette plateforme ({r.data.get('_pivot_source')})")
    anchors = [r for r in accounts if out.get(r.data["_id"], {}).get("level") == CONFIRMED]

    # passe 2 : recoupements
    for r in accounts:
        if r.data["_id"] in out:
            continue
        mod, origin, dom, user = base_module(r), r.data.get("_origin"), result_domain(r), _username(r)
        if not dom:
            set_(r, POSSIBLE, "plateforme inconnue")
            continue
        others = [o for o in accounts if o is not r and base_module(o) != mod and result_domain(o) == dom
                  and not primary[id(r)].intersection(primary[id(o)])]
        if user:
            # (e) même plateforme ET même pseudo qu'un compte confirmé
            same_anchor = [o for o in anchors if result_domain(o) == dom and _username(o) == user]
            if same_anchor:
                set_(r, CONFIRMED, f"même compte que {base_module(same_anchor[0])} ({same_anchor[0].platform})")
                continue
            # (b) même pseudo par un 2e module ; un simple test « pseudo pris » ne compte pas comme preuve
            same_user = [o for o in others if _username(o) == user and not _availability_only(o)
                         and not o.data.get("keybase_proof")
                         and (base_module(o) != "gravatar" or o.data.get("verified_by_gravatar") is True)]
            if same_user:
                set_(r, PROBABLE, f"même pseudo trouvé aussi par {', '.join(sorted({base_module(o) for o in same_user}))}")
                continue
        elif origin == "email":
            # (c) deux sources liées à l'email (sans pseudo, ou source directe) sur la même plateforme
            # GHunt couvre tout google.com (YouTube, Play…) : il ne soutient qu'un résultat Google
            email_support = [o for o in others if o.data.get("_origin") == "email"
                             and not (_availability_only(r) and _availability_only(o))
                             and not (r.data.get("breach_only") and _availability_only(o))
                             and not (_availability_only(r) and o.data.get("breach_only"))
                             and not o.data.get("keybase_proof")
                             and (base_module(o) != "gravatar" or o.data.get("verified_by_gravatar") is True)
                             and (_username(o) is None or o in anchors)
                             and (base_module(o) != "ghunt" or "google" in r.platform.lower())]
            if email_support:
                set_(r, CONFIRMED, f"email trouvé aussi par {', '.join(sorted({base_module(o) for o in email_support}))}")
                continue
        if r.data.get("breach_only"):
            set_(r, UNCORROBORATED, "email présent dans une fuite de ce site, sans autre source : simple indice")
            continue
        set_(r, POSSIBLE, "une seule source")  # (d) une source sans pseudo ne soutient pas une relance

    if avatar_hashes:
        hashed_accounts = [(r, result_domain(r), avatar_hashes[url]) for r in accounts
                           if (url := avatar_url(r.data)) in avatar_hashes and result_domain(r)
                           and not r.data.get("breach_only")]
        for r, domain, fingerprint in hashed_accounts:
            platforms = sorted({other.platform for other, other_domain, other_hash in hashed_accounts
                                if other_domain != domain and fingerprint.matches(other_hash)})
            if platforms:
                out[r.data["_id"]]["reason"] += f" · même avatar sur {', '.join(platforms)}"
    return out


async def investigate(query: Query, specs: list[ModuleSpec], client: httpx.AsyncClient,
                      only: set[str] | None = None, *, hypothesis: bool = False,
                      ancestor_keys: Sequence[str] = (), record_health: bool = False,
                      unshown_observations: list[Result] | None = None) -> AsyncIterator[Event]:
    ids = itertools.count(1)
    run_id = uuid4().hex
    everything: list[Result] = []

    email_hashes = email_gravatar_hashes(query)
    initial_pivot = (Pivot(type=query.type, value=query.value, source="pivot proposé", strong=False,
                           ancestor_keys=list(ancestor_keys))
                     if hypothesis else None)

    def tag(results: list[Result], pivot: Pivot | None) -> list[Result]:
        for r in results:
            annotate(r, base_module(r))
            if base_module(r) == "keybase":
                r.data["_lookup_username"] = pivot.value if pivot else query.value
            r.data["_id"] = f"{run_id}-{next(ids)}"
            if pivot:
                r.via = f"{'email' if pivot.type is InputType.EMAIL else 'pseudo'} {pivot.value} ({pivot.source})"
                r.ancestor_keys = pivot.ancestor_keys
                if pivot.type is InputType.USERNAME and base_module(r) != "keybase":
                    r.data.setdefault("username", pivot.value)
                r.data.update(_origin="pivot", _pivot_strong=pivot.strong, _pivot_domain=pivot.domain,
                              _pivot_source=pivot.source, _pivot_type=pivot.type.value)
            elif query.type is InputType.USERNAME:
                r.data["_origin"] = "username"
                if base_module(r) != "keybase" or r.exists is not True:
                    r.data.setdefault("username", query.value)
            else:
                r.data["_origin"] = "email" if base_module(r) in EMAIL_LINKED else query.type.value
            if (pivot and not pivot.strong) or (base_module(r) == "keybase" and not _keybase_profile_attached(r)):
                r.pivots = [p.model_copy(update={"strong": False}) for p in r.pivots]
            elif base_module(r) == "pgp_keys" and result_domain(r) == "keybase.io" and not _keybase_profile_attached(r):
                r.pivots = [p.model_copy(update={"strong": False}) for p in r.pivots]
            key = r.data.setdefault("_key", observation_key(r))
            if r.pivots:
                ancestors = list(dict.fromkeys([*r.ancestor_keys, key]))
                r.pivots = [p.model_copy(update={"ancestor_keys": ancestors}) for p in r.pivots]
        everything.extend(results)
        return results

    # vague 1
    async with aclosing(iter_modules(query, specs, client)) as batches:
        async for spec, results, elapsed in batches:
            if record_health:
                await store.record_site_health(spec.name, results, elapsed)
            yield Event("module", {"module": spec.name, "elapsed": elapsed,
                                   "results": [r for r in tag(results, initial_pivot) if not r.data.get("breach_only")]})

    # vagues suivantes : relance des pseudos et emails découverts, sur MAX_HOPS sauts
    # (ex. nickc99 -> 9GAG « AKA » Xx_EXEMPLE99_xX -> archive Reddit -> email -> parcours email)
    pivot_status: dict[str, dict] = {}
    pivot_counts: dict[str, dict] = {}
    launched: list[Pivot] = []
    launched_keys: set[tuple] = set()
    incomplete = sorted({base_module(r) for r in everything
                         if r.exists is None and base_module(r) in PIVOT_PRODUCERS
                         and r.data.get("action") != "login_required"})
    specs_by_type = {
        InputType.USERNAME: modules_for(InputType.USERNAME, only),
        InputType.EMAIL: [s for s in modules_for(InputType.EMAIL, only) if s.name not in EMAIL_WAVE_EXCLUDED],
    }
    for hop in range(MAX_HOPS):
        confirmed_profiles = set()
        if any(p.profile_link for r in everything for p in r.pivots):
            confirmed_profiles = {key for key, c in confirm(everything, email_hashes=email_hashes).items()
                                  if c["level"] == CONFIRMED}
        usernames = collect_pivots(query, everything, limit=100, confirmed_profiles=confirmed_profiles)
        remaining_usernames = MAX_PIVOTS - sum(p.type is InputType.USERNAME for p in launched)
        pivots = [p for p in usernames if specs_by_type[p.type]
                  and (p.type, p.value.lower()) not in launched_keys][:remaining_usernames]
        pivots.extend(p for p in collect_email_pivots(query, everything, limit=100)
                      if specs_by_type[p.type] and (p.type, p.value.lower()) not in launched_keys)
        pivots = pivots[:MAX_PIVOTS if hop == 0 else MAX_PIVOTS_LATER_HOPS]
        if not pivots:
            break
        for p in pivots:
            launched_keys.add((p.type, p.value.lower()))
            launched.append(p)
            pivot_counts[p.value] = {"found": 0, "notfound": 0, "unknown": 0, "total": 0}
        yield Event("pivots", {"pivots": [p.model_dump(mode="json") for p in launched],
                               "modules": [f"{s.name} · {p.value}" for p in pivots for s in specs_by_type[p.type]]})
        queue: asyncio.Queue = asyncio.Queue()

        async def run_pivot(p: Pivot):
            try:
                pq = parse_input(p.value, p.type)
            except ValueError as e:
                pivot_status[p.value] = {"status": "invalid", "error": str(e)}
                return
            try:
                async with aclosing(iter_modules(pq, specs_by_type[p.type], client)) as batches:
                    async for spec, results, elapsed in batches:
                        if record_health:
                            await store.record_site_health(spec.name, results, elapsed)
                        await queue.put((p, spec, results, elapsed))
            except Exception as e:  # une relance en échec est signalée, jamais avalée
                pivot_status[p.value] = {"status": "error", "error": f"{type(e).__name__}: {e}"[:200]}
                return
            pivot_status[p.value] = {"status": "ok"}

        workers = [asyncio.ensure_future(run_pivot(p)) for p in pivots]
        done_all = asyncio.gather(*workers, return_exceptions=True)
        getter = None
        try:
            while not (done_all.done() and queue.empty()):
                getter = asyncio.ensure_future(queue.get())
                await asyncio.wait({getter, done_all}, return_when=asyncio.FIRST_COMPLETED)
                if not getter.done():
                    getter.cancel()
                    await asyncio.gather(getter, return_exceptions=True)
                    continue
                p, spec, results, elapsed = getter.result()
                counts = pivot_counts[p.value]
                for r in results:
                    r.module = f"{spec.name} · {p.value}"
                    counts["total"] += 1
                    counts["found" if r.exists else "notfound" if r.exists is False else "unknown"] += 1
                # relances : seuls les comptes trouvés sont montrés (le reste est résumé par les compteurs)
                tagged = tag(results, p)
                if unshown_observations is not None:
                    unshown_observations.extend(r for r in tagged if not r.exists)
                yield Event("module", {"module": f"{spec.name} · {p.value}", "elapsed": elapsed,
                                       "results": [r for r in tagged if r.exists
                                                   if not r.data.get("breach_only")]})
        finally:
            await cancel_and_wait(done_all, *([getter] if getter is not None else []))
    pivots = launched

    # confirmation croisée
    avatar_candidates = [(url, result_domain(r)) for r in everything
                         if is_account(r) and not r.data.get("breach_only") and (url := avatar_url(r.data))]
    hashes = {}
    if len({domain for _, domain in avatar_candidates if domain}) > 1:
        hashes = await fingerprint_urls(url for url, domain in avatar_candidates if domain)
    confirmations = confirm(everything, hashes, email_hashes)
    for r in everything:
        if hashes and is_account(r) and (fingerprint := hashes.get(avatar_url(r.data))):
            # La comparaison entre recherches n'a besoin que de l'empreinte exacte déjà calculée.
            r.data["_avatar_sha256"] = fingerprint.sha256
        c = confirmations.get(r.data["_id"])
        if c:
            r.confirmation, r.confirmation_reason = c["level"], c["reason"]
    # fuites corroborées par une autre source : envoyées seulement maintenant ; les autres restent un indice
    late = [r for r in everything if r.data.get("breach_only") and r.confirmation not in (None, UNCORROBORATED)]
    confirmations = {k: v for k, v in confirmations.items() if v["level"] != UNCORROBORATED}
    yield Event("confirm", {"confirmations": confirmations, "incomplete": incomplete, "late_results": late,
                            "proposed_pivots": [p.model_dump(mode="json")
                                                for p in proposed_pivots(query, everything, launched=launched)],
                            "pivots": [{**p.model_dump(mode="json"), **pivot_status.get(p.value, {"status": "not_run"}),
                                        "counts": pivot_counts[p.value]} for p in pivots]})

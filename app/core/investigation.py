"""Enquête complète : 1re vague, relance des pivots, puis confirmation croisée.

1. Les modules du type d'entrée tournent (vague 1).
2. Les identifiants découverts (pivots : pseudos des comptes liés, etc.) sont relancés sur les
   modules de pseudo (vague 2), au plus MAX_PIVOTS, les plus fiables d'abord.
3. Chaque compte trouvé reçoit un niveau (règles arbitrées par le débat multi-agents du 2026-11-30) :
   - « confirmé » : (a) source directe pour l'email cherché (GHunt, LastPass, profil Gravatar, compte lié
     vérifié par Gravatar) ; (c) deux sources liées à l'email sur la même plateforme ; (e) relance d'un pseudo
     sur la plateforme où il a été déclaré, ou même compte (plateforme + pseudo) qu'un résultat confirmé ;
   - « probable » : compte lié non vérifié par Gravatar ; ou même pseudo trouvé par deux modules
     indépendants sur la même plateforme (b) : le compte existe, sans preuve qu'il appartient à la cible ;
   - « possible » : une seule source indirecte ; toujours pour un pseudo deviné (début d'adresse) (f) ;
     une fuite seule (XposedOrNot, data.breach_only) n'est jamais un compte : non corroborée, elle reste dans l'info.
   - (g) preuve Keybase signée : le compte prouvé est confirmé, la preuve elle-même est probable.
   (d) une source sans pseudo (user-scanner, GHunt) ne soutient jamais une relance de pseudo.
"""
from __future__ import annotations

import asyncio
import itertools
import re
from dataclasses import dataclass, field
from typing import AsyncIterator
from urllib.parse import urlsplit

import httpx

from app.core.avatars import AvatarHash, avatar_url, fingerprint_urls
from app.core.inputs import parse_input
from app.core.models import InputType, Pivot, Query, Result
from app.core.registry import ModuleSpec, modules_for
from app.core.runner import iter_modules
from app.core.status import INFO_MODULES, LINK_MODULES, annotate

MAX_PIVOTS = 4
MAX_HOPS = 2  # relances de relances : 2 sauts au plus
MAX_PIVOTS_LATER_HOPS = 3
# le service répond directement pour l'email cherché : pas besoin d'une 2e source
DIRECT_MODULES = {"ghunt", "gravatar", "lastpass", "github_email", "pgp_keys"}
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
    parts = host.split(".")
    if len(parts) >= 3 and len(parts[-2]) <= 3 and len(parts[-1]) == 2:  # co.uk, com.br…
        base = ".".join(parts[-3:])
    else:
        base = ".".join(parts[-2:])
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


def valid_guess(value: str) -> bool:
    """Un pseudo deviné (pivot faible) n'est relancé que s'il est assez distinctif."""
    return value.lower() not in GENERIC_LOCAL_PARTS and bool(LOCAL_PART_RE.match(value))


def collect_pivots(query: Query, results: list[Result], limit: int = MAX_PIVOTS) -> list[Pivot]:
    # pivots forts (comptes déclarés) toujours ; pivots faibles seulement s'ils sont assez distinctifs
    # (le pseudo Gravatar « beau » relancé partout donnait ~30 comptes d'homonymes)
    found = [p for r in results if r.exists for p in r.pivots
             if p.type is InputType.USERNAME and (p.strong or valid_guess(p.value))]
    local = email_local_pivot(query)
    if local:
        found.append(local)
    seen = {query.value.lower()} if query.type is InputType.USERNAME else set()
    unique: list[Pivot] = []
    for p in sorted(found, key=lambda p: not p.strong):  # les pivots fiables d'abord
        key = p.value.lower()
        if key not in seen:
            seen.add(key)
            unique.append(p)
    return unique[:limit]


MAX_EMAIL_PIVOTS = 2
# modules d'infrastructure du domaine : sans intérêt pour un email découvert en cours de route
EMAIL_WAVE_EXCLUDED = {"dns_mx", "crtsh"}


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


def confirm(results: list[Result], avatar_hashes: dict[str, AvatarHash] | None = None) -> dict[str, dict]:
    """id du résultat -> {"level": confirmé|probable|possible, "reason": texte}."""
    accounts = [r for r in results if is_account(r)]
    out: dict[str, dict] = {}

    def set_(r: Result, level: str, reason: str) -> None:
        out[r.data["_id"]] = {"level": level, "reason": reason}

    # passe 1 : sources directes (a), relances sur la plateforme où le pseudo a été déclaré (e)
    for r in accounts:
        mod, origin = base_module(r), r.data.get("_origin")
        if origin == "email" and mod in DIRECT_MODULES:
            if mod == "gravatar" and r.data.get("verified_by_gravatar") is False:
                set_(r, PROBABLE, "compte déclaré sur le profil Gravatar, non vérifié par Gravatar")
            else:
                set_(r, CONFIRMED, f"source directe pour l'email ({mod})")
        elif origin == "pivot" and r.data.get("_pivot_type") == "email" and mod in DIRECT_MODULES:
            # l'email a été publié par la personne, mais rien ne prouve encore que c'est la cible elle-même
            set_(r, PROBABLE, f"source directe pour un email publié ({r.data.get('_pivot_source')})")
        elif (origin == "pivot" and r.data.get("_pivot_strong") and r.data.get("_pivot_domain")
              and base_domain(r.data["_pivot_domain"]) == result_domain(r)):
            set_(r, CONFIRMED, f"pseudo déclaré pour cette plateforme ({r.data.get('_pivot_source')})")
    anchors = [r for r in accounts if out.get(r.data["_id"], {}).get("level") == CONFIRMED]

    # (g) preuve Keybase signée : la plateforme et le pseudo d'un résultat sont prouvés par une signature
    kb_proofs = {(result_domain(r), _username(r)) for r in accounts if r.data.get("keybase_proof")}
    for r in accounts:
        if r.data["_id"] in out or r.data.get("keybase_proof"):
            continue
        if _username(r) and (result_domain(r), _username(r)) in kb_proofs:
            set_(r, CONFIRMED, "confirmé (preuve Keybase signée pour ce compte)")
    for r in accounts:  # la preuve elle-même : liée au compte Keybase, pas encore à la cible
        if r.data.get("keybase_proof") and r.data["_id"] not in out:
            set_(r, PROBABLE, "preuve Keybase signée (lien prouvé avec le compte Keybase, pas encore avec la cible)")
    anchors = [r for r in accounts if out.get(r.data["_id"], {}).get("level") == CONFIRMED]

    # passe 2 : recoupements
    for r in accounts:
        if r.data["_id"] in out:
            continue
        mod, origin, dom, user = base_module(r), r.data.get("_origin"), result_domain(r), _username(r)
        if origin == "pivot" and not r.data.get("_pivot_strong"):
            set_(r, POSSIBLE, "pseudo deviné (début de l'adresse email) : à vérifier")  # (f)
            continue
        if not dom:
            set_(r, POSSIBLE, "plateforme inconnue")
            continue
        others = [o for o in accounts if o is not r and base_module(o) != mod and result_domain(o) == dom]
        if user:
            # (e) même plateforme ET même pseudo qu'un compte confirmé
            same_anchor = [o for o in anchors if result_domain(o) == dom and _username(o) == user]
            if same_anchor:
                set_(r, CONFIRMED, f"même compte que {base_module(same_anchor[0])} ({same_anchor[0].platform})")
                continue
            # (b) même pseudo par un 2e module ; un simple test « pseudo pris » ne compte pas comme preuve
            same_user = [o for o in others if _username(o) == user]
            if any(not o.data.get("_availability_only") for o in same_user):
                set_(r, PROBABLE, f"même pseudo trouvé aussi par {', '.join(sorted({base_module(o) for o in same_user}))}")
                continue
        elif origin == "email":
            # (c) deux sources liées à l'email (sans pseudo, ou source directe) sur la même plateforme
            # GHunt couvre tout google.com (YouTube, Play…) : il ne soutient qu'un résultat Google
            email_support = [o for o in others if o.data.get("_origin") == "email"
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
                      only: set[str] | None = None) -> AsyncIterator[Event]:
    ids = itertools.count(1)
    everything: list[Result] = []

    def tag(results: list[Result], pivot: Pivot | None) -> list[Result]:
        for r in results:
            annotate(r, base_module(r))
            r.data["_id"] = f"r{next(ids)}"
            if pivot:
                r.via = f"{'email' if pivot.type is InputType.EMAIL else 'pseudo'} {pivot.value} ({pivot.source})"
                if pivot.type is InputType.USERNAME:
                    r.data.setdefault("username", pivot.value)
                r.data.update(_origin="pivot", _pivot_strong=pivot.strong, _pivot_domain=pivot.domain,
                              _pivot_source=pivot.source, _pivot_type=pivot.type.value)
            elif query.type is InputType.USERNAME:
                r.data["_origin"] = "username"
                if r.exists is not None:
                    r.data.setdefault("username", query.value)
            else:
                r.data["_origin"] = "email" if base_module(r) in EMAIL_LINKED else query.type.value
        everything.extend(results)
        return results

    # vague 1
    async for spec, results, elapsed in iter_modules(query, specs, client):
        # une fuite seule n'est montrée que si elle est corroborée (voir « late_results » à la fin)
        yield Event("module", {"module": spec.name, "elapsed": elapsed,
                               "results": [r for r in tag(results, None) if not r.data.get("breach_only")]})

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
        candidates = (collect_pivots(query, everything, limit=100)
                      + collect_email_pivots(query, everything, limit=100))
        pivots = [p for p in candidates
                  if specs_by_type[p.type] and (p.type, p.value.lower()) not in launched_keys]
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
                async for spec, results, elapsed in iter_modules(pq, specs_by_type[p.type], client):
                    await queue.put((p, spec, results, elapsed))
            except Exception as e:  # une relance en échec est signalée, jamais avalée
                pivot_status[p.value] = {"status": "error", "error": f"{type(e).__name__}: {e}"[:200]}
                return
            pivot_status[p.value] = {"status": "ok"}

        workers = [asyncio.ensure_future(run_pivot(p)) for p in pivots]
        done_all = asyncio.ensure_future(asyncio.gather(*workers, return_exceptions=True))
        try:
            while not (done_all.done() and queue.empty()):
                getter = asyncio.ensure_future(queue.get())
                await asyncio.wait({getter, done_all}, return_when=asyncio.FIRST_COMPLETED)
                if not getter.done():
                    getter.cancel()
                    continue
                p, spec, results, elapsed = getter.result()
                counts = pivot_counts[p.value]
                for r in results:
                    r.module = f"{spec.name} · {p.value}"
                    counts["total"] += 1
                    counts["found" if r.exists else "notfound" if r.exists is False else "unknown"] += 1
                # relances : seuls les comptes trouvés sont montrés (le reste est résumé par les compteurs)
                yield Event("module", {"module": f"{spec.name} · {p.value}", "elapsed": elapsed,
                                       "results": [r for r in tag([r for r in results if r.exists], p)
                                                   if not r.data.get("breach_only")]})
        finally:
            for w in workers:
                w.cancel()
            done_all.cancel()
    pivots = launched

    # confirmation croisée
    avatar_candidates = [(url, result_domain(r)) for r in everything
                         if is_account(r) and not r.data.get("breach_only") and (url := avatar_url(r.data))]
    hashes = {}
    if len({domain for _, domain in avatar_candidates if domain}) > 1:
        hashes = await fingerprint_urls(url for url, domain in avatar_candidates if domain)
    confirmations = confirm(everything, hashes)
    for r in everything:
        c = confirmations.get(r.data["_id"])
        if c:
            r.confirmation, r.confirmation_reason = c["level"], c["reason"]
    # fuites corroborées par une autre source : envoyées seulement maintenant ; les autres restent un indice
    late = [r for r in everything if r.data.get("breach_only") and r.confirmation not in (None, UNCORROBORATED)]
    confirmations = {k: v for k, v in confirmations.items() if v["level"] != UNCORROBORATED}
    yield Event("confirm", {"confirmations": confirmations, "incomplete": incomplete, "late_results": late,
                            "pivots": [{**p.model_dump(mode="json"), **pivot_status.get(p.value, {"status": "not_run"}),
                                        "counts": pivot_counts[p.value]} for p in pivots]})

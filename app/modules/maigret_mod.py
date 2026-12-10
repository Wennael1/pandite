"""Pseudo : Maigret (bibliothèque maigret==0.6.6, base locale de sites, sans clé).

Deux modules :
- `maigret` (actif par défaut) : les 150 premiers sites par rang Alexa de la base Maigret ;
- `maigret_all` (désactivé, à demander explicitement, voir maigret_all.py) : tous les sites actifs.

Garde-fous contre les faux positifs :
- la base est chargée une seule fois (premier appel), puis réutilisée ;
- seuls les CLAIMED donnent une carte, et seulement si le pseudo apparaît dans l'hôte ou le chemin de
  `url_user` (une page de recherche « ?q=pseudo », comme OP.GG, ne prouve pas un profil) ;
- liste noire de sites qui répondent « présent » pour n'importe quel pseudo (banc sur pseudo inventé) ;
- AVAILABLE, UNKNOWN et rejetés sont résumés dans un seul résultat d'information.
Un CLAIMED seul reste « possible » ; avec wmn sur le même domaine et le même pseudo, « probable » (règle b).

Données reprises quand Maigret les extrait (socid-extractor) : fullname, bio, image, location, links,
created_at. Le pseudo affiché par le site va dans `site_username` : `username` reste le pseudo cherché,
pour que la règle (b) d'investigation.py compare bien les mêmes pseudos.
"""
from __future__ import annotations

import ast
import asyncio
import logging
import os
import re
import sys
import threading
import warnings
import time
from contextvars import ContextVar
from datetime import datetime, timezone
from typing import Any
from urllib.parse import unquote, urlsplit

import httpx
from anyio import CancelScope

from app.core import store
from app.core.exclusions import MAIGRET_EXCLUDED as BLACKLIST
from app.core.inputs import parse_input
from app.core.models import InputType, Pivot, Query, Result
from app.core.profile_text import extract_aka, extract_emails
from app.core.registry import module

# Sous Windows, l'import de maigret.checking remplace la politique asyncio globale par
# WindowsSelectorEventLoopPolicy (sans sous-processus : casserait GHunt et Playwright) : on la restaure.
with warnings.catch_warnings():  # get/set_event_loop_policy sont dépréciés en Python 3.14
    warnings.simplefilter("ignore", DeprecationWarning)
    _policy = asyncio.get_event_loop_policy() if sys.platform == "win32" else None
    try:  # dépendance optionnelle : sans elle, le module répond par une erreur claire
        import maigret as _maigret_pkg
        from maigret import checking as _checking
        from maigret.checking import maigret as _maigret_search
        from maigret.result import MaigretCheckStatus
        from maigret.sites import MaigretDatabase
    except ImportError:  # pragma: no cover - dépend de l'environnement
        _maigret_pkg = None
    finally:
        if _policy is not None:
            asyncio.set_event_loop_policy(_policy)


# L'exécuteur Maigret détache les requêtes annulées par son propre délai.
_checks: ContextVar[set[asyncio.Task] | None] = ContextVar("maigret_checks", default=None)
if _maigret_pkg is not None:
    _check_site = _checking.check_site_for_username

    async def _tracked_check(*args, **kwargs):
        tasks = _checks.get()
        task = asyncio.current_task()
        if tasks is not None:
            tasks.add(task)
        try:
            return await _check_site(*args, **kwargs)
        finally:
            if tasks is not None:
                tasks.discard(task)

    _checking.check_site_for_username = _tracked_check

MISSING = "maigret non installé : pip install maigret==0.6.6"
TOP = 150
SITE_TIMEOUT = 8  # par site (secondes)
RETRIES = 1
CONNECTIONS = 30
CACHE_TTL = 6 * 3600
# champs extraits par socid-extractor -> champ commun des cartes
FIELD_MAP = {
    "fullname": ("fullname", "name", "nickname"),
    "bio": ("bio", "about", "description"),
    "image": ("image", "avatar"),
    "location": ("location", "country"),
    "created_at": ("created_at",),
}

# avatars génériques (aucun intérêt pour comparer des photos) : Pastebin, CodePen, Duolingo…
DEFAULT_IMAGE = re.compile(r"default|guest\.png|/defaults?/", re.I)

log = logging.getLogger("maigret.osint")
log.setLevel(logging.CRITICAL)  # Maigret journalise chaque site en erreur : bruit inutile ici

_db = None
_db_lock = threading.Lock()


def database():
    """Base Maigret chargée une seule fois (≈ 3 Mo de JSON), partagée par tous les appels."""
    global _db
    if _db is None:
        with _db_lock:
            if _db is None:
                path = os.path.join(os.path.dirname(_maigret_pkg.__file__), "resources", "data.json")
                _db = MaigretDatabase().load_from_path(path)
    return _db


def select_sites(top: int | None) -> dict:
    """Sites actifs triés par rang (top=None : tous), sans la liste noire."""
    sites = database().ranked_sites_dict(top=top or 10**9, disabled=False, id_type="username")
    return {name: s for name, s in sites.items() if name not in BLACKLIST}


def url_has_username(url: str | None, username: str) -> bool:
    """Le pseudo est-il dans l'hôte ou le chemin (pas seulement dans la chaîne de requête) ?"""
    if not url:
        return False
    parts = urlsplit(url)
    where = unquote(f"{parts.hostname or ''}{parts.path}").lower()
    return username.lower() in where


def _host(url: str | None) -> str | None:
    host = urlsplit(url).hostname if url else None
    return host.removeprefix("www.") if host else None


def profile_data(ids: dict | None, links: list | None) -> dict[str, Any]:
    """Champs utiles extraits par Maigret, normalisés (vides ignorés)."""
    ids = ids or {}
    data: dict[str, Any] = {}
    for key, sources in FIELD_MAP.items():
        for src in sources:
            value = ids.get(src)
            value = value.strip() if isinstance(value, str) else ""
            # repr d'un dict/liste (Habr : "{'city': None…}") ou avatar par défaut : sans valeur
            if not value or value[0] in "{[" or key == "image" and DEFAULT_IMAGE.search(value):
                continue
            if key == "image" and value.startswith("//"):
                value = "https:" + value
            data[key] = value[:500]
            break
    if isinstance(ids.get("username"), str) and ids["username"].strip():
        data["site_username"] = ids["username"].strip()
    for key in ("user_id", "twitter_id", "discord_id", "github_id"):
        if type(ids.get(key)) in (str, int):
            data[key] = str(ids[key])
    clean = [link for link in (links or []) if isinstance(link, str) and link.startswith(("http://", "https://"))]
    if clean:
        data["links"] = list(dict.fromkeys(clean))[:20]
    return data


def _extracted_values(value) -> list:
    """Les champs multiples de socid-extractor sont sérialisés en texte."""
    if isinstance(value, str) and value.startswith(("[", "{")):
        if len(value) > 4000:
            return []
        try:
            value = ast.literal_eval(value)
        except (ValueError, SyntaxError, RecursionError):
            return []
    if isinstance(value, dict):
        return list(value.values())
    if isinstance(value, list):
        return value
    return value.split(",") if isinstance(value, str) else []


def profile_pivots(info: dict, data: dict, platform: str, domain: str | None) -> list[Pivot]:
    ids = getattr(info["status"], "ids_data", None) or {}
    source = f"Maigret : {platform}"
    pivots: dict[tuple, Pivot] = {}

    def add(kind, value, label, host=domain, profile_link=False):
        if type(value) not in (str, int):
            return
        value = str(value).strip()
        if kind != "id":
            try:
                value = parse_input(value, kind).value
            except ValueError:
                return
        if value and len(value) <= 128:
            key = (kind, value.casefold())
            pivots.setdefault(key, Pivot(type=kind, value=value, source=f"{source} · {label}",
                                         domain=host, strong=False, profile_link=profile_link))

    social_links = [
        link for link in _extracted_values(ids.get("social_links"))
        if isinstance(link, str) and link.startswith(("https://", "http://"))
    ]
    for link in list(dict.fromkeys(data.get("links", []) + social_links))[:20]:
        try:
            parts = urlsplit(link)
            host = (parts.hostname or "").removeprefix("www.")
        except ValueError:
            continue
        if not host:
            continue
        db = database()
        clean_parts = parts._replace(path=parts.path.rstrip("/"), query="", fragment="")
        linked_ids = db.extract_ids_from_url(link)
        if not linked_ids and clean_parts.geturl() != link:
            linked_ids = db.extract_ids_from_url(clean_parts.geturl())
        if not linked_ids and host == "x.com":
            linked_ids = db.extract_ids_from_url(clean_parts._replace(netloc="twitter.com").geturl())
        for value, kind in linked_ids.items():
            add(InputType.USERNAME if kind == "username" else "id", value, f"compte lié ({kind})",
                host, profile_link=kind == "username")
    for value, kind in (info.get("ids_usernames") or {}).items():
        add(InputType.USERNAME if kind == "username" else "id", value, kind)
    for kind, value in ids.items():
        if kind == "username" or kind.endswith(("_username", "_usernames")) or kind == "usernames":
            for username in _extracted_values(value):
                add(InputType.USERNAME, username, kind)
        elif kind in {"email", "emails", "mail", "email_address"} or kind.endswith(("_email", "_emails")):
            for email in _extracted_values(value):
                add(InputType.EMAIL, email, kind)
        elif kind.endswith(("_id", "_uid", "userid")) or kind in {"id", "uid", "orcid", "uidme_uguid"}:
            add("id", value, kind)
    bio = data.get("bio", "")
    for value in extract_aka(bio):
        add(InputType.USERNAME, value, "alias dans la bio")
    for value in extract_emails(bio):
        add(InputType.EMAIL, value, "email dans la bio")
    return list(pivots.values())


def to_results(raw: dict, username: str, module_name: str, total: int, elapsed: float,
               timed_out: bool = False) -> list[Result]:
    """Résultats Maigret -> une carte par CLAIMED retenu + un résumé."""
    cards: list[Result] = []
    counts = {"available": 0, "unknown": 0, "rejected": 0}
    rejected: list[str] = []
    collected_at = datetime.now(timezone.utc)
    for name, info in raw.items():
        check = info.get("status")
        status = getattr(check, "status", None)
        if status is MaigretCheckStatus.CLAIMED:
            url = info.get("url_user") or getattr(check, "site_url_user", None)
            if name in BLACKLIST or not url_has_username(url, username):
                counts["rejected"] += 1
                rejected.append(name)
                continue
            site = info.get("site")
            data: dict[str, Any] = {"username": username, "source": "maigret"}
            tags = getattr(site, "tags", None) or getattr(check, "tags", None)
            if tags:
                data["tags"] = list(tags)[:6]
            data.update(profile_data(getattr(check, "ids_data", None), info.get("ids_links")))
            domain = _host(url) or _host(getattr(site, "url_main", None))
            cards.append(Result(module=module_name, platform=name, exists=True, url=url,
                                evidence_url=info.get("url_probe") or url, collected_at=collected_at,
                                latency=getattr(check, "query_time", None),
                                domain=domain, data=data, pivots=profile_pivots(info, data, name, domain)))
        elif status is MaigretCheckStatus.AVAILABLE:
            counts["available"] += 1
        else:  # UNKNOWN, ILLEGAL, ou absent du dictionnaire (non terminé)
            counts["unknown"] += 1
    counts["unknown"] += max(0, total - len(raw))
    summary = {"sites": total, "claimed": len(cards), **counts, "elapsed": round(elapsed, 1)}
    if rejected:
        summary["rejected_sites"] = sorted(rejected)[:30]
    if timed_out:
        summary["partial"] = True
    cards.append(Result(module=module_name, platform=f"Maigret : {total} sites vérifiés", category="info",
                        url="https://github.com/soxoj/maigret", exists=True, collected_at=collected_at, data=summary))
    return cards


async def scan(query: Query, module_name: str, top: int | None, deadline: float,
               connections: int = CONNECTIONS) -> list[Result]:
    if _maigret_pkg is None:
        return [Result(module=module_name, platform="Maigret", exists=None, category="info", error=MISSING)]
    username = query.value
    key = f"pivots:{top or 'all'}:{username.lower()}"
    try:
        cached = await store.cache_get(module_name, key)
    except Exception:  # cache indisponible : on interroge quand même
        cached = None
    if cached:
        results = [Result(**r) for r in cached if r["platform"] not in BLACKLIST]
        removed = len(cached) - len(results)
        if removed:
            for result in results:
                if result.category == "info" and "claimed" in result.data:
                    result.data["claimed"] -= removed
                    result.data["rejected"] += removed
        return results

    sites = await asyncio.to_thread(select_sites, top)
    raw: dict = {}
    start = time.monotonic()
    timed_out = False
    checks: set[asyncio.Task] = set()
    token = _checks.set(checks)
    try:
        await asyncio.wait_for(
            _maigret_search(username, sites, log, timeout=SITE_TIMEOUT, retries=RETRIES,
                            max_connections=connections, is_parsing_enabled=True, no_progressbar=True,
                            dns_resolver="threaded",  # aiodns ne marche pas avec la boucle Proactor (Windows)
                            output_container=raw),
            timeout=deadline)
    except asyncio.TimeoutError:
        timed_out = True  # résultats partiels conservés grâce à output_container
    except Exception as e:  # noqa: BLE001 - erreur interne de la bibliothèque
        return [Result(module=module_name, platform="Maigret", exists=None, category="info",
                       error=f"{type(e).__name__}: {e}"[:200])]
    finally:
        _checks.reset(token)
        with CancelScope(shield=True):
            await asyncio.gather(*checks, return_exceptions=True)
    results = to_results(raw, username, module_name, len(sites), time.monotonic() - start, timed_out)
    if not timed_out:
        try:
            await store.cache_set(module_name, key, [r.model_dump(mode="json") for r in results], CACHE_TTL)
        except Exception:
            pass
    return results


@module(name="maigret", inputs={InputType.USERNAME}, timeout=60,
        description=f"Maigret, {TOP} sites les plus fréquentés, avec nom, bio et image quand disponibles")
async def run(query: Query, client: httpx.AsyncClient) -> list[Result]:
    return await scan(query, "maigret", TOP, deadline=50)

"""Journal d'audit d'une recherche : ce que chaque module a demandé, quand, et ce qu'il a obtenu.

Pour chaque exécution de module (vague 1 et relances) : module, version (empreinte du fichier et versions
des bibliothèques qu'il importe), heure UTC de début, durée, statut, et la liste des requêtes HTTP
(URL exacte demandée, statut, redirection, URL finale), plus les réponses relues dans le cache.

Les requêtes sont notées par les crochets de request_limits.py (httpx, aiohttp, curl_cffi) dans la
variable de contexte `current_run` ; rien n'est noté hors d'une recherche. Les paramètres sensibles
(token, clé…) sont retirés des URL. Le journal est rangé avec l'historique (même durée de conservation,
effacé par DELETE /api/me).
"""
from __future__ import annotations

import hashlib
import importlib.metadata
import inspect
import re
import sys
from collections import Counter
from contextvars import ContextVar
from datetime import datetime, timezone
from functools import lru_cache

import httpx

MAX_REQUESTS = 60  # requêtes détaillées par exécution de module (le total reste compté)

# exécution de module en cours : {"requests": [...], "requests_total": n, "cache": [...]}
current_run: ContextVar[dict | None] = ContextVar("pandite_audit_run", default=None)
# journal de la recherche en cours : liste des exécutions de modules (posée par l'API)
search_log: ContextVar[list[dict] | None] = ContextVar("pandite_audit_log", default=None)

_SENSITIVE = ("token", "authorization", "password", "secret", "api_key", "apikey", "csrf", "key", "sig")


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def clean_url(value: str | None) -> str | None:
    """URL http(s) sans identifiants ni paramètre sensible, sinon None."""
    if not isinstance(value, str) or not value:
        return None
    try:
        url = httpx.URL(value)
    except (httpx.InvalidURL, ValueError, TypeError):
        return None
    if url.scheme not in ("https", "http") or not url.host or url.userinfo:
        return None
    for key in url.params:
        low = key.lower()
        if any(word == low or (len(word) > 3 and word in low) for word in _SENSITIVE):
            url = url.copy_remove_param(key)
    return str(url)


def record_request(method: str, url: str) -> dict | None:
    """Note une requête sortante ; renvoie l'entrée à compléter (statut, durée), ou None hors recherche."""
    run = current_run.get()
    if run is None:
        return None
    run["requests_total"] = run.get("requests_total", 0) + 1
    if len(run["requests"]) >= MAX_REQUESTS:
        return None
    entry = {"method": method.upper(), "url": clean_url(url) or "(adresse masquée)", "at": utc_now()}
    run["requests"].append(entry)
    return entry


def complete_request(entry: dict | None, *, status: int | None = None, location: str | None = None,
                     final_url: str | None = None, error: BaseException | None = None, started: float | None = None,
                     ended: float | None = None) -> None:
    if entry is None:
        return
    if status is not None:
        entry["status"] = status
    if location:
        entry["location"] = clean_url(location) or "(adresse masquée)"
    if final_url and clean_url(final_url) != entry["url"]:
        entry["final_url"] = clean_url(final_url) or "(adresse masquée)"
    if error is not None:
        entry["error"] = type(error).__name__
    if started is not None and ended is not None:
        entry["ms"] = round((ended - started) * 1000)


def record_cache_hit(module: str, key: str) -> None:
    run = current_run.get()
    if run is not None:
        run["cache"].append({"module": module, "at": utc_now()})


def follow_redirects(requests: list[dict]) -> list[dict]:
    """Ajoute à chaque requête de départ l'URL finale atteinte en suivant les redirections notées."""
    by_url = {}
    for entry in requests:
        by_url.setdefault(entry["url"], entry)
    reached = set()
    for entry in requests:
        if entry.get("location") in by_url:
            reached.add(id(by_url[entry["location"]]))
    for entry in requests:
        if id(entry) in reached:
            entry["redirect"] = True
            continue
        seen, current = set(), entry
        while current.get("location") in by_url and current["location"] not in seen:
            seen.add(current["location"])
            current = by_url[current["location"]]
        if current is not entry:
            entry["final_url"] = current.get("final_url") or current["url"]
            if "status" in current:
                entry["final_status"] = current["status"]
    return requests


_IMPORT = re.compile(r"^\s*(?:from|import)\s+([A-Za-z_][\w]*)", re.M)


@lru_cache(maxsize=None)
def _version_of(module_name: str, source_file: str | None) -> str:
    parts = []
    source = ""
    if source_file:
        try:
            with open(source_file, "rb") as fh:
                raw = fh.read()
            parts.append("pandite:" + hashlib.sha256(raw).hexdigest()[:12])
            source = raw.decode("utf-8", "replace")
        except OSError:
            pass
    dists = importlib.metadata.packages_distributions()
    found = set()
    for top in _IMPORT.findall(source):
        if top in sys.stdlib_module_names or top == "app":
            continue
        for dist in dists.get(top, []):
            if dist in found:
                continue
            found.add(dist)
            try:
                parts.append(f"{dist} {importlib.metadata.version(dist)}")
            except importlib.metadata.PackageNotFoundError:
                pass
    return " ; ".join(parts) or "inconnue"


def module_version(func) -> str:
    """« pandite:<12 premiers caractères du SHA-256 du fichier> ; maigret 0.6.6 ; … »."""
    try:
        source_file = inspect.getsourcefile(func)
    except TypeError:
        source_file = None
    return _version_of(getattr(func, "__module__", ""), source_file)


def module_status(results, error: str | None) -> tuple[str, dict[str, int]]:
    if results and all(r.status_detail == "not_applicable" for r in results):
        return "not_applicable", {}
    unknowns = [r for r in results if r.exists is None and r.status_detail != "info"]
    causes = Counter(r.status_detail for r in unknowns if r.status_detail)
    if error:
        return ("timeout" if error.startswith("timeout") else "error"), dict(causes)
    if results and len(unknowns) == len(results):
        return "failed", dict(causes)
    return ("partial" if unknowns else "ok"), dict(causes)


def entry_for(spec_name: str, version: str, query, started_at: str, duration: float, results, run: dict,
              error: str | None) -> dict:
    status, causes = module_status(results, error)
    counts = Counter(r.status_detail if r.status_detail in {"info", "not_applicable"} else "found" if r.exists
                     else "notfound" if r.exists is False else "unknown" for r in results)
    return {
        "module": spec_name, "version": version, "input": {"type": getattr(query.type, "value", str(query.type)),
                                                           "value": query.value,
                                                           **({"keyword": query.keyword} if query.keyword else {})},
        "started_at": started_at, "duration": round(duration, 3), "status": status,
        "error": error, "causes": causes, "results": dict(counts),
        "requests": follow_redirects(run["requests"]), "requests_total": run.get("requests_total", 0),
        "cache_hits": len(run["cache"]),
    }

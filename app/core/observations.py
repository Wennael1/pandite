"""Relevé minimal des observations d'une recherche, et comparaison de deux recherches de l'historique.

Une observation = un résultat réduit à ce qui sert à la comparaison : clé stable (plateforme + pseudo, ou
module + élément), existe oui / non / inconnu, cause d'un inconnu, niveau de confirmation, URL, et une
empreinte SHA-256 des données publiques (pour voir qu'un profil a changé sans en garder le contenu).

Comparaison (ancienne -> récente), en séparant ce qui ne doit pas être confondu :
- apparus : trouvés dans la récente, absents ou non trouvés dans l'ancienne ;
- disparus : trouvés dans l'ancienne et explicitement non trouvés dans la récente (absence observée) ;
- injoignables : trouvés dans l'ancienne, mais la source n'a pas répondu dans la récente (rien n'est conclu) ;
- non relancés : trouvés dans l'ancienne, absents du relevé récent (module non lancé) ;
- changés : trouvés des deux côtés, avec une URL, un niveau ou des données différents.
"""
from __future__ import annotations

import hashlib
import json
from urllib.parse import urlsplit

from app.core.models import Result

DISPLAY_KEYS = ("display_name", "name", "fullname", "full_name")


def _host(r: Result) -> str:
    host = r.domain or ""
    if not host and r.url:
        try:
            host = urlsplit(r.url).hostname or ""
        except ValueError:
            host = ""
    return host.lower().removeprefix("www.")


def _username(r: Result) -> str:
    user = r.data.get("username")
    if user:
        return str(user).lstrip("@").lower()
    if r.availability or r.url is None:
        return ""
    try:
        segments = [s for s in urlsplit(r.url).path.split("/") if s]
    except ValueError:
        return ""
    return segments[-1].lstrip("@").lower() if segments else ""


def observation_key(r: Result) -> str:
    """Clé stable d'une recherche à l'autre (les _id changent à chaque exécution)."""
    if r.category == "account":
        site = _host(r) or r.platform.lower()
        return f"account|{site}|{_username(r)}"
    return f"{r.category or 'info'}|{r.module.split(' ·')[0]}|{r.platform.lower()}"


def data_digest(data: dict) -> str:
    public = {k: v for k, v in data.items() if not k.startswith("_")}
    raw = json.dumps(public, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def observe(results: list[Result]) -> list[dict]:
    """Relevé gardé avec l'historique. Les pistes (liens générés) ne sont pas des observations."""
    seen: dict[str, dict] = {}
    for r in results:
        if r.category == "link":
            continue
        key = observation_key(r)
        if r.exists:
            item = {"key": key, "platform": r.platform, "module": r.module, "exists": True,
                    "confirmation": r.confirmation, "url": r.url, "data_sha256": data_digest(r.data)}
            name = next((r.data[k] for k in DISPLAY_KEYS if isinstance(r.data.get(k), str) and r.data[k]), None)
            if name:
                item["name"] = name[:200]
        else:
            item = {"key": key, "platform": r.platform, "module": r.module, "exists": r.exists}
            if r.exists is None:
                item["cause"] = r.status_detail or "error"
        previous = seen.get(key)
        # plusieurs modules sur la même clé : un « trouvé » l'emporte sur un « non trouvé », lui-même sur un inconnu
        rank = lambda o: 2 if o["exists"] else 1 if o["exists"] is False else 0  # noqa: E731
        if previous is None or rank(item) > rank(previous):
            seen[key] = item
        elif previous["exists"] and item["exists"]:
            previous["module"] = ", ".join(sorted(set(previous["module"].split(", ")) | {item["module"]}))
    return list(seen.values())


CHANGE_FIELDS = (("url", "URL"), ("confirmation", "niveau"), ("name", "nom affiché"), ("data_sha256", "données publiques"))


def compare(old: list[dict], new: list[dict]) -> dict:
    before = {o["key"]: o for o in old}
    after = {o["key"]: o for o in new}
    out = {"appeared": [], "disappeared": [], "unreachable": [], "not_rerun": [], "changed": [], "unchanged": 0}
    for key, o in after.items():
        if o["exists"] and not (before.get(key) or {}).get("exists"):
            out["appeared"].append(o)
    for key, o in before.items():
        if not o["exists"]:
            continue
        n = after.get(key)
        if n is None:
            out["not_rerun"].append(o)
        elif n["exists"] is False:
            out["disappeared"].append(o)
        elif n["exists"] is None:
            out["unreachable"].append({**o, "cause": n.get("cause")})
        else:
            diffs = [{"field": label, "before": o.get(f), "after": n.get(f)}
                     for f, label in CHANGE_FIELDS if o.get(f) != n.get(f)]
            if diffs:
                out["changed"].append({**n, "changes": diffs})
            else:
                out["unchanged"] += 1
    for k in ("appeared", "disappeared", "unreachable", "not_rerun", "changed"):
        out[k].sort(key=lambda o: (o["platform"].lower(), o["key"]))
    return out

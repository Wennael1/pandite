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


def _comparison_item(item: dict) -> dict:
    # Bluesky développe un pseudo court dans .bsky.social, y compris dans les anciens relevés.
    site, _, username = item["key"].rpartition("|")
    if site == "account|bsky.app" and username and username.replace("-", "").isalnum():
        return {**item, "key": item["key"] + ".bsky.social"}
    return item


def data_digest(data: dict) -> str:
    public = {k: v for k, v in data.items() if not k.startswith("_")}
    raw = json.dumps(public, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _stable_id(r: Result) -> str | None:
    if r.category != "account" or not _host(r):
        return None
    host = _host(r)
    if host == "bsky.app":
        did = r.data.get("did")
        return did if isinstance(did, str) and did.startswith("did:") else None
    field = {"github.com": "github_id", "x.com": "twitter_id", "twitter.com": "twitter_id",
             "discord.com": "discord_id", "twitch.tv": "twitch_id", "chess.com": "player_id"}.get(host)
    for key in filter(None, (field, "user_id")):
        value = r.data.get(key)
        if type(value) in (str, int) and str(value).isascii() and str(value).isdecimal():
            return str(value).lstrip("0") or "0"
    return None


def observe(results: list[Result]) -> list[dict]:
    """Relevé gardé avec l'historique. Les pistes (liens générés) ne sont pas des observations."""
    seen: dict[str, dict] = {}
    for r in results:
        if r.category == "link" or r.status_detail == "not_applicable":
            continue
        key = _comparison_item({"key": observation_key(r)})["key"]
        if r.exists:
            item = {"key": key, "platform": r.platform, "module": r.module, "exists": True,
                    "confirmation": r.confirmation, "url": r.url, "data_sha256": data_digest(r.data)}
            if stable_id := _stable_id(r):
                item["stable_id"] = stable_id
            name = next((r.data[k] for k in DISPLAY_KEYS if isinstance(r.data.get(k), str) and r.data[k]), None)
            if name:
                item["name"] = name[:200]
        else:
            item = {"key": key, "platform": r.platform, "module": r.module, "exists": r.exists}
            if r.exists is None:
                item["cause"] = r.status_detail or "error"
                if not _host(r) and r.platform == r.module.split(" ·", 1)[0]:
                    item["module_failure"] = True
        previous = seen.get(key)
        # plusieurs modules sur la même clé : un « trouvé » l'emporte sur un « non trouvé », lui-même sur un inconnu
        rank = lambda o: 2 if o["exists"] else 1 if o["exists"] is False else 0  # noqa: E731
        if previous is None or rank(item) > rank(previous):
            seen[key] = item
        elif previous["exists"] and item["exists"]:
            previous["module"] = ", ".join(sorted(set(previous["module"].split(", ")) | {item["module"]}))
            if "stable_id" in item and previous.setdefault("stable_id", item["stable_id"]) != item["stable_id"]:
                previous["_conflicting_id"] = True
    return list(seen.values())


CHANGE_FIELDS = (("url", "URL"), ("confirmation", "niveau"), ("name", "nom affiché"), ("data_sha256", "données publiques"))


def _account_identity(o: dict) -> tuple[str, str] | None:
    key = o["key"].split("|", 2)
    if o["exists"] and o.get("stable_id") and not o.get("_conflicting_id") and len(key) == 3 and key[0] == "account":
        return key[1], o["stable_id"]
    return None


def _identities(observations: list[dict]) -> dict[tuple[str, str], list[dict]]:
    identities: dict[tuple[str, str], list[dict]] = {}
    for o in observations:
        if (identity := _account_identity(o)) is not None:
            identities.setdefault(identity, []).append(o)
    return identities


def _account_change(old: dict, new: dict, field: str, before: str, after: str) -> dict:
    return {**new, "previous_url": old.get("url"),
            "changes": [{"field": field, "before": before, "after": after}]}


def _modules(item: dict) -> set[str]:
    return {name.split(" · ", 1)[0] for name in item.get("module", "").split(", ") if name}


def _covers_failure(failure: dict, previous: dict) -> bool:
    modules = _modules(failure)
    if not (modules & _modules(previous)):
        return False
    key = failure["key"]
    platform = failure["platform"].lower()
    if failure.get("module_failure") or (platform in modules and
                                         (not key.startswith("account|") or key.startswith(f"account|{platform}|"))):
        return True
    return key.endswith("|") and previous["key"].startswith(key)


def compare(old: list[dict], new: list[dict]) -> dict:
    old, new = [_comparison_item(o) for o in old], [_comparison_item(o) for o in new]
    before = {o["key"]: o for o in old}
    after = {o["key"]: o for o in new}
    out = {"appeared": [], "disappeared": [], "unreachable": [], "not_rerun": [], "changed": [],
           "renamed": [], "reassigned": [], "unchanged": 0}
    moved_from, moved_to = set(), set()
    old_ids, new_ids = _identities(old), _identities(new)
    for identity in old_ids.keys() & new_ids.keys():
        if len(old_ids[identity]) != 1 or len(new_ids[identity]) != 1:
            continue
        o, n = old_ids[identity][0], new_ids[identity][0]
        old_user, new_user = (item["key"].split("|", 2)[2] for item in (o, n))
        if old_user and new_user and old_user != new_user:
            out["renamed"].append(_account_change(o, n, "pseudo", old_user, new_user))
            moved_from.add(o["key"])
            moved_to.add(n["key"])

    # Un échec global de module n'a parfois ni plateforme ni pseudo dans le relevé récent.
    outages = [n for n in new if n["exists"] is None]
    for key, o in after.items():
        if o["exists"] and key not in moved_to and not (before.get(key) or {}).get("exists"):
            out["appeared"].append(o)
    for key, o in before.items():
        if not o["exists"]:
            continue
        n = after.get(key)
        if (n and (a := _account_identity(o)) and (b := _account_identity(n))
                and a != b and key.split("|", 2)[2]):
            out["reassigned"].append(_account_change(o, n, "identifiant stable", a[1], b[1]))
            continue
        if key in moved_from:
            continue
        if n is None:
            failure = next((f for f in outages if _covers_failure(f, o)), None)
            if failure:
                out["unreachable"].append({**o, "cause": failure.get("cause")})
            else:
                out["not_rerun"].append(o)
        elif n["exists"] is False:
            out["disappeared"].append(o)
        elif n["exists"] is None:
            out["unreachable"].append({**o, "cause": n.get("cause")})
        elif key not in moved_to:
            diffs = [{"field": label, "before": o.get(f), "after": n.get(f)}
                     for f, label in CHANGE_FIELDS if o.get(f) != n.get(f)]
            if diffs:
                out["changed"].append({**n, "changes": diffs})
            else:
                out["unchanged"] += 1
    for k in ("appeared", "disappeared", "unreachable", "not_rerun", "changed", "renamed", "reassigned"):
        out[k].sort(key=lambda o: (o["platform"].lower(), o["key"]))
    return out

"""Domaine / IP -> enregistrement RDAP (successeur du WHOIS), avec repli WHOIS port 43.

Domaine : registrar, dates de création, d'expiration et de modification, statuts, serveurs DNS,
titulaire ou organisation quand ils ne sont pas masqués, âge du domaine (alerte sous 30 jours).
IP : nom du réseau (netname), bloc CIDR, organisation, pays, contact abuse.

Sources (gratuites, sans clé, passives : ce sont les registres publics, rien n'est envoyé à la cible) :
- bootstrap IANA (data.iana.org/rdap/dns.json, ipv4.json, ipv6.json, en cache 7 jours) qui donne le
  serveur RDAP de chaque extension ou bloc d'IP ; rdap.org (redirecteur) si le bootstrap est injoignable ;
- le .fr (et les autres extensions AFNIC) passe par rdap.nic.fr ;
- pour un domaine « mince » (.com, .org…), 2e saut vers le RDAP du registrar (links rel=related),
  seul à connaître le titulaire ;
- sans serveur RDAP (.de, .eu, .it…) : WHOIS port 43, serveur donné par whois.iana.org (en cache 7 jours).

Jamais de pivot vers le registrar, un relais de confidentialité, un contact abuse ou une organisation :
seul l'email en clair d'un titulaire personne physique est relancé.
"""
from __future__ import annotations

import asyncio
import ipaddress
import re
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urljoin

import httpx

from app.core import store
from app.core.http import get_with_retry
from app.core.icons import _is_public_host
from app.core.models import InputType, Pivot, Query, Result
from app.core.registry import module

BOOTSTRAP = "https://data.iana.org/rdap/{kind}.json"
FALLBACK_RDAP = "https://rdap.org/"
AFNIC = "https://rdap.nic.fr/"
AFNIC_TLDS = {"fr", "re", "pm", "tf", "wf", "yt"}
HEADERS = {"Accept": "application/rdap+json, application/json", "User-Agent": "pandite (recherche personnelle)"}
BOOTSTRAP_TTL = 7 * 86400
RECORD_TTL = 24 * 3600
HOP_TIMEOUT = 12
WHOIS_TIMEOUT = 10
WHOIS_MAX = 200_000
YOUNG_DAYS = 30
MAX_NS = 13

# valeurs qui signifient « masqué » (RGPD, service de confidentialité)
MASK_RE = re.compile(r"redacted|privacy|not disclosed|withheld|non-public|data protected|gdpr masked|"
                     r"statutory masking|private (person|registrant|registration)|whoisguard|domains by proxy|"
                     r"contact privacy|perfect privacy|identity protect|on behalf of", re.I)
RELAY_DOMAINS = ("contact.gandi.net", "domain-contact.org", "whoisprivacy", "withheldforprivacy", "privacyguardian",
                 "domainsbyproxy", "contactprivacy", "proxy.dreamhost", "anonymised.email", "identity-protect",
                 "whoisproxy", "protecteddomainservices", "privacy")
ROLE_LOCALS = {"abuse", "noc", "hostmaster", "postmaster", "privacy", "noreply", "no-reply", "webmaster",
               "support", "domains", "domain", "dns", "admin", "tech", "registrar", "legal", "info", "contact"}
ORG_RE = re.compile(r"\b(inc|llc|ltd|limited|gmbh|ag|sa|sas|sarl|sasu|eurl|sci|s\.a\.|corp|corporation|company|co\.|"
                    r"foundation|fondation|association|assoc|university|université|universite|institut|institute|"
                    r"ministère|ministere|ministry|government|gouvernement|bv|b\.v\.|nv|n\.v\.|plc|kg|oy|srl|"
                    r"spa|s\.p\.a\.|group|groupe|society|société|societe|registry|council|agency|agence|club|"
                    r"centre|center|network|networks|media|press|editrice)\b", re.I)


# --- utilitaires ---
def parse_date(value: Any) -> str | None:
    """Date ISO (AAAA-MM-JJ) depuis RDAP ou WHOIS (2025-01-02T…, 02.01.2025, 02-Jan-2025, 2025/01/02…)."""
    s = str(value or "").strip()
    if m := re.search(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", s):
        y, mo, d = m.groups()
    elif m := re.search(r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})", s):
        d, mo, y = m.groups()
    elif m := re.search(r"(\d{1,2})[- ]([A-Za-z]{3})[a-z]*[- ,]+(\d{4})", s):
        d, mon, y = m.groups()
        months = "jan feb mar apr may jun jul aug sep oct nov dec".split()
        if mon.lower() not in months:
            return None
        mo = str(months.index(mon.lower()) + 1)
    else:
        return None
    try:
        return datetime(int(y), int(mo), int(d)).strftime("%Y-%m-%d")
    except ValueError:
        return None


def domain_age(created: str | None, now: datetime | None = None) -> int | None:
    if not created:
        return None
    now = now or datetime.now(timezone.utc)
    return (now.date() - datetime.strptime(created, "%Y-%m-%d").date()).days


def age_fields(created: str | None, now: datetime | None = None) -> dict:
    """age_jours, âge lisible et alerte « moins de 30 jours » (signal fréquent d'hameçonnage)."""
    days = domain_age(created, now)
    if days is None or days < 0:  # date de création dans le futur : mal lue, pas d'âge
        return {}
    out: dict[str, Any] = {"age_jours": days}
    if days >= 365:
        years = days // 365
        out["age"] = f"{years} an{'s' if years > 1 else ''}"
    else:
        out["age"] = f"{days} jour{'s' if days > 1 else ''}"
    if 0 <= days < YOUNG_DAYS:
        out["alerte"] = (f"Domaine créé il y a {days} jour{'s' if days > 1 else ''} (moins de {YOUNG_DAYS} jours) : "
                         "signal fréquent d'hameçonnage ou de site jetable")
    return out


def is_masked(value: str | None) -> bool:
    return bool(value) and bool(MASK_RE.search(value))


def is_relay_email(email: str) -> bool:
    dom = email.rsplit("@", 1)[-1].lower()
    return any(r in dom for r in RELAY_DOMAINS)


def looks_like_org(name: str | None) -> bool:
    return bool(name) and bool(ORG_RE.search(name))


def _host(url: str) -> str:
    return httpx.URL(url).host


# --- bootstrap IANA ---
async def _bootstrap(client: httpx.AsyncClient, kind: str) -> list | None:
    """Liste « services » du fichier IANA (en cache 7 jours) ; None si injoignable."""
    cached = await store.cache_get("rdap_bootstrap", kind)
    if cached is not None:
        return cached
    try:
        r = await get_with_retry(client, BOOTSTRAP.format(kind=kind), timeout=HOP_TIMEOUT)
        services = r.json()["services"] if r.status_code == 200 else None
    except (httpx.HTTPError, ValueError, KeyError):
        return None
    if services:
        await store.cache_set("rdap_bootstrap", kind, services, BOOTSTRAP_TTL)
    return services


def server_for_domain(services: list, domain: str) -> str | None:
    """Serveur RDAP de l'extension la plus longue qui correspond (le .fr passe toujours par l'AFNIC)."""
    labels = domain.lower().split(".")
    if labels[-1] in AFNIC_TLDS:
        return AFNIC
    table = {tld.lower(): urls for tlds, urls in services for tld in tlds}
    for i in range(1, len(labels)):
        urls = table.get(".".join(labels[i:]))
        if urls:
            return _pick_https(urls)
    return None


def server_for_ip(services: list, ip: str) -> str | None:
    addr = ipaddress.ip_address(ip)
    best: tuple[int, str] | None = None
    for blocks, urls in services:
        for block in blocks:
            try:
                net = ipaddress.ip_network(block, strict=False)
            except ValueError:
                continue
            if net.version == addr.version and addr in net and (best is None or net.prefixlen > best[0]):
                best = (net.prefixlen, _pick_https(urls))
    return best[1] if best else None


def _pick_https(urls: list[str]) -> str:
    url = next((u for u in urls if u.startswith("https://")), urls[0])
    return url if url.endswith("/") else url + "/"


# --- RDAP ---
async def _rdap_get(client: httpx.AsyncClient, url: str, untrusted: bool = False) -> tuple[int, dict | None]:
    """(statut, JSON) en cache 24 h ; statut 0 = injoignable.
    `untrusted` : adresse donnée par une réponse tierce (registrar) : chaque saut doit viser un hôte public."""
    cached = await store.cache_get("rdap", url)
    if cached is not None:
        return cached["status"], cached["data"]
    target = url
    try:
        for _ in range(5):
            if untrusted and not await _is_public_host(httpx.URL(target).host):
                return 0, None
            r = await get_with_retry(client, target, timeout=HOP_TIMEOUT, headers=HEADERS,
                                     follow_redirects=not untrusted)
            if not (untrusted and r.is_redirect and "location" in r.headers):
                break
            target = urljoin(target, r.headers["location"])
        else:
            return 0, None
    except httpx.HTTPError:
        return 0, None
    data = None
    if r.status_code == 200:
        try:
            data = r.json()
        except ValueError:
            return 0, None
    if r.status_code in (200, 404):
        await store.cache_set("rdap", url, {"status": r.status_code, "data": data}, RECORD_TTL)
    return r.status_code, data


def vcard(entity: dict) -> dict:
    """vCard jCard -> {fn, org, kind, emails, tels, cc, region, city, country_label}."""
    out: dict[str, Any] = {"emails": [], "tels": []}
    arr = entity.get("vcardArray") or []
    props = arr[1] if len(arr) > 1 and isinstance(arr[1], list) else []
    for p in props:
        if not isinstance(p, list) or len(p) < 4:
            continue
        name, params, _type, value = p[0], p[1] or {}, p[2], p[3]
        if name in ("fn", "org", "kind"):
            v = value[0] if isinstance(value, list) and value else value
            if isinstance(v, str) and v.strip():
                out[name] = v.strip()
        elif name == "email" and isinstance(value, str) and "@" in value:
            out["emails"].append(value.strip().lower())
        elif name == "tel" and isinstance(value, str) and value.strip():
            out["tels"].append(value.removeprefix("tel:").strip())
        elif name == "adr":
            if params.get("cc"):
                out["cc"] = str(params["cc"]).upper()
            if isinstance(value, list):
                if len(value) > 4 and isinstance(value[4], str) and value[4].strip():
                    out["region"] = value[4].strip()
                if len(value) > 3 and isinstance(value[3], str) and value[3].strip():
                    out["city"] = value[3].strip()
                if len(value) > 6 and isinstance(value[6], str) and value[6].strip():
                    out["country_label"] = value[6].strip()
            label = params.get("label")
            if isinstance(label, str) and label.strip() and "country_label" not in out:
                out["country_label"] = label.strip().splitlines()[-1].strip()
    # AFNIC : « contact type » ORGANIZATION / PERSON dans les remarques
    for rem in entity.get("remarks") or []:
        if (rem.get("type") or "").lower() == "contact type":
            desc = " ".join(rem.get("description") or []).upper()
            out["kind"] = "org" if "ORGANIZATION" in desc else "individual" if "PERSON" in desc else out.get("kind")
        if "redacted" in (rem.get("title") or "").lower():
            out["redacted"] = True
    return out


def walk_entities(entities: list | None, parent_roles: tuple = ()) -> list[tuple[set[str], dict, dict]]:
    """Toutes les entités (y compris imbriquées) : (rôles, vCard, entité brute)."""
    out = []
    for e in entities or []:
        roles = {r.lower() for r in e.get("roles") or []}
        out.append((roles, vcard(e), e))
        out += walk_entities(e.get("entities"), tuple(roles))
    return out


def _events(d: dict) -> dict[str, str]:
    ev: dict[str, str] = {}
    for e in d.get("events") or []:
        action = (e.get("eventAction") or "").lower()
        date = parse_date(e.get("eventDate"))
        if date and action not in ev:
            ev[action] = date
    return ev


def _redacted_fields(d: dict) -> list[str]:
    names = []
    for r in d.get("redacted") or []:
        n = (r.get("name") or {})
        names.append(n.get("description") or n.get("type") or "")
    return [n for n in names if n]


def parse_domain(registry: dict, registrar: dict | None = None, now: datetime | None = None) -> tuple[dict, list[Pivot]]:
    """Fiche domaine fusionnée : registre (dates, statuts, NS) + registrar (titulaire, si 2e saut)."""
    registrar = registrar or {}
    domain = (registry.get("ldhName") or registrar.get("ldhName") or "").lower()
    ev = _events(registry)
    ev_rar = _events(registrar)
    created = ev.get("registration") or ev_rar.get("registration")
    expires = ev.get("expiration") or ev_rar.get("expiration") or ev_rar.get("registrar expiration")
    changed = ev.get("last changed") or ev_rar.get("last changed")

    ents_registry = walk_entities(registry.get("entities"))
    ents_rar = walk_entities(registrar.get("entities"))
    everything = ents_rar + ents_registry  # le registrar d'abord : c'est lui qui connaît le titulaire

    data: dict[str, Any] = {"domain": domain}
    rar = next((v for roles, v, _ in everything if "registrar" in roles), {})
    if rar.get("fn") or rar.get("org"):
        data["registrar"] = rar.get("fn") or rar.get("org")
    if created:
        data["creation"] = created
    if expires:
        data["expiration"] = expires
    if changed:
        data["modification"] = changed
    data.update(age_fields(created, now))
    statuses = list(dict.fromkeys(s for s in (registry.get("status") or []) + (registrar.get("status") or [])))
    if statuses:
        data["statuts"] = statuses
    ns = [n.get("ldhName", "").lower().rstrip(".") for n in (registry.get("nameservers") or registrar.get("nameservers") or [])]
    if ns:
        data["ns"] = sorted({n for n in ns if n})[:MAX_NS]

    pivots: list[Pivot] = []
    holder = next((v for roles, v, _ in everything if "registrant" in roles), None)
    redacted = _redacted_fields(registry) + _redacted_fields(registrar)
    if holder is not None:
        name, org = holder.get("fn"), holder.get("org")
        name_masked = not name or is_masked(name) or any("registrant name" in r.lower() for r in redacted)
        org_ok = org if org and not is_masked(org) else None
        kind = holder.get("kind")
        if kind == "org" or org_ok or (not name_masked and looks_like_org(name)):
            owner_kind = "organisation"
        elif kind == "individual" and not name_masked:
            owner_kind = "personne"
        else:
            owner_kind = None
        if org_ok:
            data["organisation"] = org_ok
        if not name_masked and name.lower() != (org_ok or "").lower():
            data["titulaire"] = name
        if name_masked:
            data["titulaire_masque"] = True
        if owner_kind:
            data["owner_kind"] = owner_kind
        if holder.get("cc"):
            data["country"] = holder["cc"]
        if holder.get("region") and not is_masked(holder["region"]):
            data["region"] = holder["region"]
        if owner_kind == "organisation" and holder.get("city") and not is_masked(holder["city"]):
            data["city"] = holder["city"]
        rar_domains = {e.rsplit("@", 1)[-1] for e in rar.get("emails", [])}
        for email in holder.get("emails", []):
            local, dom = email.split("@", 1)
            if is_relay_email(email) or is_masked(email):
                data["email_titulaire"] = "masqué (relais de confidentialité)"
                continue
            data["email_titulaire"] = email
            # seul l'email en clair d'une personne est relancé ; jamais une organisation, un rôle ou le registrar
            if owner_kind == "personne" and local not in ROLE_LOCALS and dom not in rar_domains:
                pivots.append(Pivot(type=InputType.EMAIL, value=email, strong=True,
                                    source=f"RDAP : email du titulaire de {domain}"))
            break
    abuse = next((v["emails"][0] for roles, v, _ in everything if "abuse" in roles and v.get("emails")), None)
    if abuse:
        data["contact_abuse_registrar"] = abuse
    return data, pivots


def parse_ip(d: dict) -> dict:
    """Fiche IP : netname, bloc CIDR, organisation, pays, contact abuse (jamais un pivot)."""
    data: dict[str, Any] = {}
    if d.get("name"):
        data["netname"] = d["name"]
    cidrs = []
    for c in d.get("cidr0_cidrs") or []:
        prefix = c.get("v4prefix") or c.get("v6prefix")
        if prefix and c.get("length") is not None:
            cidrs.append(f"{prefix}/{c['length']}")
    if not cidrs and d.get("startAddress") and d.get("endAddress"):
        try:
            cidrs = [str(n) for n in ipaddress.summarize_address_range(
                ipaddress.ip_address(d["startAddress"]), ipaddress.ip_address(d["endAddress"]))]
        except (ValueError, TypeError):
            pass
    if cidrs:
        data["bloc"] = cidrs[:8]
    if d.get("startAddress") and d.get("endAddress"):
        data["plage"] = f"{d['startAddress']} - {d['endAddress']}"
    if d.get("type"):
        data["type_allocation"] = d["type"]
    ents = walk_entities(d.get("entities"))
    holder = next((v for roles, v, _ in ents if "registrant" in roles and v.get("kind") == "org"), None) \
        or next((v for roles, v, _ in ents if "registrant" in roles), None)
    if holder:
        if holder.get("fn") or holder.get("org"):
            data["org"] = holder.get("fn") or holder.get("org")
    elif org := next((v.get("org") for _, v, _ in ents if v.get("org")), None):
        data["org"] = org
    country = d.get("country") or (holder or {}).get("cc") or (holder or {}).get("country_label")
    if country:
        data["country"] = country
    abuse = next((v["emails"][0] for roles, v, _ in ents if "abuse" in roles and v.get("emails")), None)
    if abuse:
        data["contact_abuse"] = abuse
    ev = _events(d)
    if ev.get("registration"):
        data["creation"] = ev["registration"]
    if ev.get("last changed"):
        data["modification"] = ev["last changed"]
    if d.get("handle"):
        data["handle"] = d["handle"]
    return data


def related_registrar_url(registry: dict, domain: str) -> str | None:
    """Lien vers le RDAP du registrar (2e saut), s'il pointe bien vers ce domaine sur un autre serveur."""
    self_host = next((_host(l["href"]) for l in registry.get("links") or []
                      if l.get("rel") == "self" and l.get("href")), None)
    for link in registry.get("links") or []:
        href = link.get("href") or ""
        if link.get("rel") == "related" and href.lower().rstrip("/").endswith("/domain/" + domain) \
                and href.startswith("https://") and _host(href) != self_host:
            return href
    return None


# --- WHOIS port 43 ---
async def whois_query(host: str, query: str, timeout: float = WHOIS_TIMEOUT) -> str:
    """Requête WHOIS brute (TCP 43), lecture jusqu'à la fermeture, 10 s au total."""
    async def go() -> str:
        reader, writer = await asyncio.open_connection(host, 43)
        try:
            writer.write((query + "\r\n").encode("ascii", "ignore"))
            await writer.drain()
            chunks, size = [], 0
            while size < WHOIS_MAX:
                chunk = await reader.read(8192)
                if not chunk:
                    break
                chunks.append(chunk)
                size += len(chunk)
        finally:
            writer.close()
        raw = b"".join(chunks)
        try:
            return raw.decode("utf-8")
        except UnicodeDecodeError:
            return raw.decode("latin-1")
    return await asyncio.wait_for(go(), timeout)


def iana_refer(text: str) -> str | None:
    for line in text.splitlines():
        m = re.match(r"\s*(refer|whois):\s*(\S+)", line, re.I)
        if m:
            return m.group(2).lower()
    return None


async def whois_server(key: str) -> str | None:
    """Serveur WHOIS d'une extension (ou d'une IP) selon whois.iana.org ; extension en cache 7 jours."""
    cacheable = not any(c in key for c in ".:")
    if cacheable:
        cached = await store.cache_get("whois_server", key)
        if cached is not None:
            return cached or None
    try:
        server = iana_refer(await whois_query("whois.iana.org", key))
    except (OSError, asyncio.TimeoutError):
        return None
    if cacheable:
        await store.cache_set("whois_server", key, server or "", BOOTSTRAP_TTL)
    return server


_NOT_FOUND = re.compile(r"no match|not found|no entries found|no data found|status:\s*free|no object found|"
                        r"domain not registered|available for registration|nothing found", re.I)
_SECTION = re.compile(r"^([A-Za-z][A-Za-z /-]{1,40}?):?\s*$")
_KV = re.compile(r"^\s*([A-Za-z][A-Za-z0-9 _/().-]{0,60}?)\s*:\s*(.*\S)?\s*$")


def parse_whois(text: str) -> dict[str, list[tuple[str, str]]]:
    """WHOIS texte -> {section: [(clé, valeur)]} ; section '' pour les lignes à plat.

    Gère les deux familles : « Registrant Organization: X » (gTLD) et les blocs indentés
    « Registrant\\n  Organization: X » (.it, .eu…). Les lignes sans clé d'un bloc vont sous la clé ''.
    """
    out: dict[str, list[tuple[str, str]]] = {"": []}
    section = ""
    for raw in text.splitlines():
        if not raw.strip():
            section = ""
            continue
        if raw.lstrip().startswith(("%", "#", ">>>", "*")):
            continue
        indented = raw.startswith((" ", "\t"))
        if not indented:
            m = _SECTION.match(raw)
            kv = _KV.match(raw)
            if m and not (kv and kv.group(2)):
                section = m.group(1).strip().lower()
                out.setdefault(section, [])
                continue
            section = ""
        kv = _KV.match(raw)
        if kv and kv.group(2) and not re.match(r"^\s*https?$", kv.group(1), re.I):
            out.setdefault(section, []).append((kv.group(1).strip().lower(), kv.group(2).strip()))
        else:
            out.setdefault(section, []).append(("", raw.strip()))
    return out


def _first(pairs: list[tuple[str, str]], pattern: str) -> str | None:
    rx = re.compile(pattern, re.I)
    return next((v for k, v in pairs if k and rx.search(k)), None)


def _all(pairs: list[tuple[str, str]], pattern: str) -> list[str]:
    rx = re.compile(pattern, re.I)
    return [v for k, v in pairs if k and rx.search(k)]


def whois_domain(text: str, domain: str, now: datetime | None = None) -> dict | None:
    """Fiche domaine depuis un WHOIS texte ; None si le domaine est inconnu du registre."""
    if _NOT_FOUND.search(text) and not re.search(r"creat|registered|registrar", text, re.I):
        return None
    sec = parse_whois(text)
    flat = sec.get("", [])
    data: dict[str, Any] = {"domain": domain}
    rar_sec = next((v for k, v in sec.items() if k.startswith(("registrar", "sponsoring registrar"))), [])
    registrar = (_first(flat, r"^(sponsoring )?registrar( name)?$") or _first(rar_sec, r"^(name|organi[sz]ation|org)$"))
    if registrar and not registrar.lower().startswith("http"):
        data["registrar"] = registrar
    created = parse_date(_first(flat, r"creat|^registered( on)?$|registration (date|time)|^registered date"))
    expires = parse_date(_first(flat, r"expir|paid-till|renewal"))
    changed = parse_date(_first(flat, r"updated|last update|changed|modified|last-update"))
    if created:
        data["creation"] = created
    if expires:
        data["expiration"] = expires
    if changed:
        data["modification"] = changed
    data.update(age_fields(created, now))
    statuses = list(dict.fromkeys(s.split()[0] for s in _all(flat, r"^(domain )?status$") if s.split()))
    if statuses:
        data["statuts"] = statuses
    ns_sec = next((v for k, v in sec.items() if k.startswith(("name server", "nameserver", "nserver", "dns"))), [])
    ns = _all(flat, r"^(name ?server|nserver|ns)$") + [v for k, v in ns_sec if not k or re.search(r"server|^ns", k)]
    ns = sorted({n.split()[0].lower().rstrip(".") for n in ns if n.split() and "." in n.split()[0]})
    if ns:
        data["ns"] = ns[:MAX_NS]
    reg_sec = next((v for k, v in sec.items() if k.startswith(("registrant", "holder", "titulaire", "owner"))), [])
    org = _first(flat, r"^(registrant )?(organi[sz]ation|org(-name)?)$") or _first(reg_sec, r"organi[sz]ation|^org")
    name = _first(flat, r"^registrant( name)?$|^holder$|^owner$") or _first(reg_sec, r"^name$")
    masked_block = any(is_masked(v) for _, v in reg_sec)
    if org and not is_masked(org):
        data["organisation"] = org
        data["owner_kind"] = "organisation"
    if name and not is_masked(name) and name != data.get("organisation"):
        data["titulaire"] = name
        if "owner_kind" not in data and looks_like_org(name):
            data["owner_kind"] = "organisation"
    if (name and is_masked(name)) or (org and is_masked(org)) or masked_block:
        data["titulaire_masque"] = True
    country = _first(flat, r"^registrant country") or _first(reg_sec, r"country")
    if country and not is_masked(country):
        data["country"] = country
    return data


def whois_ip(text: str) -> dict:
    flat = [p for pairs in parse_whois(text).values() for p in pairs]
    data: dict[str, Any] = {}
    if v := _first(flat, r"^netname$"):
        data["netname"] = v
    if v := _first(flat, r"^(cidr|route|inet6num)$"):
        data["bloc"] = [c.strip() for c in v.split(",")][:8]
    if v := _first(flat, r"^(inetnum|netrange)$"):
        data["plage"] = v
    if v := _first(flat, r"^(org-name|orgname|owner|descr)$"):
        data["org"] = v
    if v := _first(flat, r"^country$"):
        data["country"] = v.upper()
    if v := (_first(flat, r"abuse-mailbox|orgabuseemail|abuse.*e-?mail") or
             next((e for e in re.findall(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", text) if e.lower().startswith("abuse")), None)):
        data["contact_abuse"] = v.lower()
    return data


# --- module ---
def _base(kind: str, target: str, source: str) -> dict:
    return dict(module="rdap", platform=f"{source} {target}", domain="iana.org", category="info",
                url=f"https://client.rdap.org/?type={kind}&object={target}")


async def _domain(domain: str, client: httpx.AsyncClient) -> Result:
    services = await _bootstrap(client, "dns")
    base_url = server_for_domain(services, domain) if services else (AFNIC if domain.rsplit(".", 1)[-1] in AFNIC_TLDS
                                                                     else FALLBACK_RDAP)
    if base_url:
        labels = domain.split(".")
        # un sous-domaine (www.python.org) n'a pas d'enregistrement : on remonte jusqu'au domaine enregistré
        candidates = [".".join(labels[i:]) for i in range(0, max(1, len(labels) - 1))][:3]
        unreachable = False
        for cand in candidates:
            status, registry = await _rdap_get(client, f"{base_url}domain/{cand}")
            if status == 200 and registry:
                registrar = None
                if hop := related_registrar_url(registry, cand):
                    st2, registrar = await _rdap_get(client, hop, untrusted=True)
                    registrar = registrar if st2 == 200 else None
                registry.setdefault("ldhName", cand)
                data, pivots = parse_domain(registry, registrar)
                if cand != domain:
                    data["resolved_from"] = domain
                data["sources"] = [_host(f"{base_url}x")] + ([_host(hop)] if registrar and hop else [])
                return Result(**_base("domain", cand, "RDAP"), exists=True, data=data, pivots=pivots)
            if status != 404:
                unreachable = True
                break
        if not unreachable:
            return Result(**_base("domain", domain, "RDAP"), exists=False,
                          data={"domain": domain, "note": "aucun enregistrement : domaine libre ou sous-domaine"})
    # pas de RDAP pour cette extension (.de, .eu, .it…) ou serveur injoignable : WHOIS port 43
    return await _whois_domain(domain)


async def _whois_domain(domain: str) -> Result:
    labels = domain.split(".")
    tld = labels[-1]
    server = await whois_server(tld)
    if not server:
        return Result(**_base("domain", domain, "WHOIS"), exists=None, status_detail="network",
                      error="ni RDAP ni serveur WHOIS joignable pour cette extension")
    for cand in [".".join(labels[i:]) for i in range(0, max(1, len(labels) - 1))][:3]:
        try:
            text = await whois_query(server, cand)
        except (OSError, asyncio.TimeoutError) as e:
            return Result(**_base("domain", domain, "WHOIS"), exists=None, status_detail="network",
                          error=f"WHOIS {server} injoignable ({type(e).__name__})")
        data = whois_domain(text, cand)
        if data and len(data) > 1:
            if cand != domain:
                data["resolved_from"] = domain
            data["sources"] = [f"WHOIS {server}"]
            return Result(**_base("domain", cand, "WHOIS"), exists=True, data=data)
    return Result(**_base("domain", domain, "WHOIS"), exists=False,
                  data={"domain": domain, "note": f"aucun enregistrement chez {server}"})


async def _ip(ip: str, client: httpx.AsyncClient) -> Result:
    addr = ipaddress.ip_address(ip)
    if addr.is_private or addr.is_loopback or addr.is_reserved or addr.is_link_local or addr.is_multicast:
        return Result(**_base("ip", ip, "RDAP"), exists=False, data={"ip": ip, "note": "adresse privée ou réservée"})
    services = await _bootstrap(client, f"ipv{addr.version}")
    base_url = (server_for_ip(services, ip) if services else None) or FALLBACK_RDAP
    status, d = await _rdap_get(client, f"{base_url}ip/{ip}")
    if status == 200 and d:
        data = {"ip": ip, **parse_ip(d)}
        data["sources"] = [_host(f"{base_url}x")]
        return Result(**_base("ip", ip, "RDAP"), exists=True, data=data)
    server = await whois_server(ip)
    if server:
        try:
            data = whois_ip(await whois_query(server, ip))
        except (OSError, asyncio.TimeoutError):
            data = {}
        if data:
            return Result(**_base("ip", ip, "WHOIS"), exists=True, data={"ip": ip, **data, "sources": [f"WHOIS {server}"]})
    return Result(**_base("ip", ip, "RDAP"), exists=None, status_detail="network",
                  error=f"RDAP injoignable (HTTP {status or 'aucune réponse'}) et WHOIS sans réponse")


@module(name="rdap", inputs={InputType.DOMAIN, InputType.IP}, timeout=40,
        description="RDAP / WHOIS : registrar, dates, âge du domaine, titulaire non masqué ; pour une IP réseau, bloc, organisation, abuse")
async def run(query: Query, client: httpx.AsyncClient) -> list[Result]:
    if query.type is InputType.IP:
        return [await _ip(query.value, client)]
    return [await _domain(query.value.lower().rstrip("."), client)]

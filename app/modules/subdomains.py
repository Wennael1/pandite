"""Domaine -> sous-domaines fusionnés de plusieurs sources passives, puis résolus (actif / mort).

Sources (gratuites, sans clé) :
- crt.sh et Cert Spotter (Certificate Transparency : noms présents dans les certificats émis) ;
- HackerTarget hostsearch (~50 requêtes / jour sans clé, cache partagé avec site_history).

Ensuite, uniquement des requêtes DNS ordinaires (aucune connexion aux serveurs de la cible) :
- résolution de MAX_RESOLVE sous-domaines au plus (sémaphore de 20) : actif (A / AAAA) ou mort ;
- wildcard : un nom aléatoire qui résout = le domaine répond à tout, « actif » ne prouve alors rien ;
- étiquette « sensible » (dev, staging, admin, vpn, jenkins…) d'après le nom seul ;
- CNAME vers un service tiers connu (GitHub Pages, Heroku, S3, Azure, Netlify, Shopify…) ; si la cible
  du CNAME n'existe plus (NXDOMAIN), le sous-domaine est un CANDIDAT au subdomain takeover. Aucune requête
  HTTP de test n'est envoyée : c'est une piste à vérifier, pas une preuve.
"""
from __future__ import annotations

import asyncio
import re
import secrets

import dns.asyncresolver
import dns.exception
import dns.name
import dns.resolver
import httpx

from app.core import store
from app.core.http import get_with_retry
from app.core.models import InputType, Query, Result
from app.core.registry import module
from app.modules.site_history import subdomains as hostsearch_subdomains

CRTSH = "https://crt.sh/"
HOST_RE = re.compile(r"^(?:\*\.)?([a-z0-9-]+\.)+[a-z0-9-]+$")
CERTSPOTTER = "https://api.certspotter.com/v1/issuances"
HEADERS = {"Accept": "application/json", "User-Agent": "pandite (recherche personnelle)"}
TTL = 24 * 3600
MAX_RESOLVE = 80
CONCURRENCY = 20
DNS_LIFETIME = 3.0
MAX_LIST = 150

# mots d'un nom d'hôte qui désignent souvent un service interne, de test ou d'administration
SENSITIVE = {
    "dev", "develop", "development", "staging", "stage", "stg", "test", "testing", "qa", "uat", "preprod",
    "preproduction", "recette", "beta", "demo", "sandbox", "admin", "administrator", "adm", "backoffice", "bo",
    "vpn", "api", "jenkins", "git", "gitlab", "github", "bitbucket", "svn", "jira", "confluence", "wiki",
    "mail", "webmail", "smtp", "imap", "pop", "mx", "owa", "exchange", "autodiscover", "internal", "intranet",
    "extranet", "corp", "private", "backup", "bak", "db", "sql", "mysql", "postgres", "mongo", "redis",
    "phpmyadmin", "pma", "grafana", "kibana", "elastic", "elasticsearch", "prometheus", "monitor",
    "monitoring", "nagios", "zabbix", "portal", "sso", "auth", "login", "remote", "rdp", "citrix", "ftp",
    "sftp", "ci", "build", "docker", "registry", "k8s", "kube", "kubernetes", "old", "legacy", "cpanel",
    "plesk", "webdisk", "panel", "console", "dashboard", "secure", "files", "upload", "cdn-origin", "origin",
}

# (suffixe du CNAME, service) : hébergeurs où un CNAME orphelin peut être réclamé par un tiers
TAKEOVER_SERVICES = [
    (".github.io", "GitHub Pages"), (".herokuapp.com", "Heroku"), (".herokudns.com", "Heroku"),
    (".s3.amazonaws.com", "Amazon S3"), (".s3-website", "Amazon S3"), ("amazonaws.com", "AWS"),
    (".cloudfront.net", "CloudFront"), (".elasticbeanstalk.com", "AWS Elastic Beanstalk"),
    (".azurewebsites.net", "Azure App Service"), (".cloudapp.net", "Azure Cloud Services"),
    (".cloudapp.azure.com", "Azure"), (".trafficmanager.net", "Azure Traffic Manager"),
    (".blob.core.windows.net", "Azure Blob"), (".azureedge.net", "Azure CDN"), (".azure-api.net", "Azure API"),
    (".netlify.app", "Netlify"), (".netlify.com", "Netlify"), (".myshopify.com", "Shopify"),
    ("shops.myshopify.com", "Shopify"), (".vercel.app", "Vercel"), (".now.sh", "Vercel"),
    (".pantheonsite.io", "Pantheon"), (".ghost.io", "Ghost"), (".surge.sh", "Surge"),
    (".bitbucket.io", "Bitbucket"), (".zendesk.com", "Zendesk"), (".freshdesk.com", "Freshdesk"),
    (".helpscoutdocs.com", "Help Scout"), (".readme.io", "ReadMe"), (".wordpress.com", "WordPress.com"),
    (".tumblr.com", "Tumblr"), (".wpengine.com", "WP Engine"), (".fly.dev", "Fly.io"),
    (".unbouncepages.com", "Unbounce"), (".webflow.io", "Webflow"), (".strikinglydns.com", "Strikingly"),
    (".cargocollective.com", "Cargo"), (".launchrock.com", "LaunchRock"), (".teamwork.com", "Teamwork"),
    (".uservoice.com", "UserVoice"), (".firebaseapp.com", "Firebase"), (".web.app", "Firebase"),
    (".gitlab.io", "GitLab Pages"), (".agilecrm.com", "Agile CRM"), (".statuspage.io", "Statuspage"),
]


def sensitive_tags(host: str, domain: str) -> list[str]:
    """Mots sensibles dans la partie propre au sous-domaine (« dev-api.ex.com » -> ['dev', 'api'])."""
    prefix = host[: -len(domain)].rstrip(".") if host.endswith(domain) else host
    tokens = [re.sub(r"\d+$", "", t) for t in re.split(r"[.\-_]", prefix) if t]
    return list(dict.fromkeys(t for t in tokens if t in SENSITIVE))


def third_party(cname: str | None) -> str | None:
    if not cname:
        return None
    c = cname.lower().rstrip(".")
    for suffix, name in TAKEOVER_SERVICES:
        if suffix in c:
            return name
    return None


def crtsh_hosts(rows: list[dict]) -> set[str]:
    """Noms d'hôtes des certificats crt.sh, sans « *. » (aussi utilisé par le module crtsh)."""
    out: set[str] = set()
    for row in rows if isinstance(rows, list) else []:
        for name in (row.get("name_value") or "").lower().split("\n"):
            name = name.strip()
            if HOST_RE.match(name):  # écarte les emails des certificats S/MIME
                out.add(name.removeprefix("*."))
    return out


def parse_crtsh(rows: list[dict], domain: str) -> set[str]:
    return {h for h in crtsh_hosts(rows) if h.endswith("." + domain)}


def parse_certspotter(rows: list[dict], domain: str) -> set[str]:
    out: set[str] = set()
    for row in rows if isinstance(rows, list) else []:
        for name in row.get("dns_names") or []:
            name = name.lower().strip().removeprefix("*.")
            if HOST_RE.match(name) and name.endswith("." + domain):
                out.add(name)
    return out


def parse_hostsearch_lines(lines: list[str], domain: str) -> set[str]:
    """Lignes « hôte → ip » de site_history.subdomains -> hôtes."""
    return {h for h in (x.split(" → ")[0].strip() for x in lines) if h.endswith("." + domain)}


def pick(sources: dict[str, set[str]], domain: str, n: int = MAX_RESOLVE) -> list[str]:
    """Les n sous-domaines à résoudre : sensibles d'abord, puis vus par plusieurs sources, puis les plus courts."""
    seen: dict[str, int] = {}
    for hosts in sources.values():
        for h in hosts:
            seen[h] = seen.get(h, 0) + 1
    return sorted(seen, key=lambda h: (not sensitive_tags(h, domain), -seen[h], h.count("."), len(h), h))[:n]


_inflight: dict[str, asyncio.Future] = {}


async def _cached_json(client: httpx.AsyncClient, source: str, url: str, params: dict, timeout: float,
                       retry: bool = True):
    """JSON en cache 24 h. Rend (données, erreur). Sans `retry` : une seule tentative (crt.sh lent).
    Deux appels simultanés à la même adresse (modules crtsh et subdomains) partagent une seule requête."""
    key = url + "?" + "&".join(f"{k}={v}" for k, v in params.items())
    cached = await store.cache_get(source, key)
    if cached is not None:
        return cached, None
    task = _inflight.get(key)
    if task is None:
        task = _inflight[key] = asyncio.ensure_future(_fetch_json(client, source, key, url, params, timeout, retry))
        task.add_done_callback(lambda _: _inflight.pop(key, None))
    return await asyncio.shield(task)  # un appelant annulé n'annule pas la requête de l'autre


async def _fetch_json(client: httpx.AsyncClient, source: str, key: str, url: str, params: dict, timeout: float,
                      retry: bool):
    try:
        if retry:
            r = await get_with_retry(client, url, timeout=timeout, params=params, headers=HEADERS)
        else:
            r = await client.get(url, timeout=timeout, params=params, headers=HEADERS)
    except httpx.TimeoutException:
        return None, f"{source} : délai dépassé"
    except httpx.HTTPError as e:
        return None, f"{source} injoignable ({type(e).__name__})"
    if r.status_code == 429:
        return None, f"{source} : quota atteint (429)"
    if r.status_code != 200:
        return None, f"{source} : HTTP {r.status_code}"
    try:
        data = r.json()
    except ValueError:  # crt.sh renvoie une page HTML quand il est surchargé
        return None, f"{source} : réponse non JSON (surchargé ?)"
    await store.cache_set(source, key, data, TTL)
    return data, None


async def gather_sources(client: httpx.AsyncClient, domain: str) -> tuple[dict[str, set[str]], list[str]]:
    crt, cs, hs = await asyncio.gather(
        _cached_json(client, "crtsh", CRTSH, {"q": f"%.{domain}", "output": "json"}, 40, retry=False),
        _cached_json(client, "certspotter", CERTSPOTTER,
                     {"domain": domain, "include_subdomains": "true", "expand": "dns_names"}, 20),
        hostsearch_subdomains(client, domain),
    )
    sources: dict[str, set[str]] = {}
    errors: list[str] = []
    if crt[0] is not None:
        sources["crt.sh"] = parse_crtsh(crt[0], domain)
    else:
        errors.append(crt[1])
    if cs[0] is not None:
        sources["Cert Spotter"] = parse_certspotter(cs[0], domain)
    else:
        errors.append(cs[1])
    if hs is not None:
        sources["HackerTarget"] = parse_hostsearch_lines(hs, domain)
    else:
        errors.append("HackerTarget : quota du jour atteint ou injoignable")
    return sources, errors


def _resolver() -> dns.asyncresolver.Resolver:
    r = dns.asyncresolver.Resolver()
    r.lifetime = DNS_LIFETIME
    return r


async def resolve_host(host: str, resolver) -> dict:
    """{host, status: actif|mort|inconnu, ips, cname, dangling} — requêtes DNS uniquement."""
    out: dict = {"host": host, "status": "mort", "ips": [], "cname": None, "dangling": False}
    nxdomain = False
    for rtype in ("A", "AAAA"):
        try:
            ans = await resolver.resolve(host, rtype)
        except dns.resolver.NXDOMAIN:
            nxdomain = True
            break
        except dns.resolver.NoAnswer:
            continue
        except (dns.resolver.NoNameservers, dns.exception.Timeout):
            out["status"] = "inconnu"
            continue
        out["ips"] = sorted(r.to_text() for r in ans)
        canon = ans.canonical_name.to_text().rstrip(".").lower()
        if canon != host:
            out["cname"] = canon
        out["status"] = "actif"
        return out
    # pas d'adresse : un CNAME existe-t-il encore vers une cible disparue ?
    if nxdomain:
        out["status"] = "mort"
    try:
        ans = await resolver.resolve(host, "CNAME")
        out["cname"] = ans[0].target.to_text().rstrip(".").lower()
        out["dangling"] = nxdomain  # le nom existe (CNAME) mais sa cible, non
    except (dns.resolver.NXDOMAIN, dns.resolver.NoAnswer, dns.resolver.NoNameservers, dns.exception.Timeout):
        pass
    return out


async def wildcard_ips(domain: str, resolver) -> list[str]:
    """IP d'un nom aléatoire du domaine ; vide = pas de wildcard."""
    probe = f"osint-{secrets.token_hex(6)}.{domain}"
    try:
        return sorted(r.to_text() for r in await resolver.resolve(probe, "A"))
    except (dns.resolver.NXDOMAIN, dns.resolver.NoAnswer, dns.resolver.NoNameservers, dns.exception.Timeout):
        return []


async def resolve_all(hosts: list[str], resolver) -> list[dict]:
    sem = asyncio.Semaphore(CONCURRENCY)

    async def one(h: str) -> dict:
        async with sem:
            return await resolve_host(h, resolver)

    return await asyncio.gather(*(one(h) for h in hosts))


def summarize(domain: str, sources: dict[str, set[str]], resolved: list[dict], wildcard: list[str]) -> dict:
    every = set().union(*sources.values()) if sources else set()
    alive, dead, unknown, sensitive, services, takeover = [], [], [], [], [], []
    for r in resolved:
        h, cname = r["host"], r["cname"]
        svc = third_party(cname)
        tags = sensitive_tags(h, domain)
        if r["status"] == "actif":
            wild = bool(wildcard) and r["ips"] == wildcard and not cname
            label = f"{h} → {', '.join(r['ips'][:3])}" + (f" (CNAME {cname})" if cname else "")
            alive.append(label + (" [wildcard]" if wild else ""))
        elif r["status"] == "mort":
            dead.append(h + (f" (CNAME orphelin → {cname})" if r["dangling"] else f" (CNAME {cname})" if cname else ""))
        else:
            unknown.append(h)
        if tags:
            sensitive.append(f"{h} [{', '.join(tags)}] {r['status']}")
        if svc:
            services.append(f"{h} → {cname} ({svc})")
            if r["dangling"]:
                takeover.append(f"{h} → {cname} ({svc}) : la cible du CNAME n'existe plus")
    data: dict = {
        "domain": domain,
        "count": len(every),
        "sources": {k: len(v) for k, v in sources.items()},
        "resolus": len(resolved),
        "actifs_count": len(alive),
        "morts_count": len(dead),
        "actifs": alive[:MAX_LIST],
        "morts": dead[:MAX_LIST],
    }
    if unknown:
        data["inconnus"] = unknown[:MAX_LIST]
    if len(every) > len(resolved):
        resolved_hosts = {r["host"] for r in resolved}
        data["non_resolus"] = sorted(every - resolved_hosts)[:MAX_LIST]
        data["note_limite"] = f"{len(every)} sous-domaines trouvés, {len(resolved)} résolus (sensibles d'abord)"
    if wildcard:
        data["wildcard"] = wildcard
        data["note_wildcard"] = ("le domaine répond à n'importe quel nom (wildcard DNS) : un sous-domaine "
                                 "« actif » vers ces IP ne prouve pas qu'un service existe")
    if sensitive:
        data["sensibles"] = sensitive[:MAX_LIST]
    if services:
        data["services_tiers"] = services[:MAX_LIST]
    if takeover:
        data["takeover_candidats"] = takeover
    return data


@module(name="subdomains", inputs={InputType.DOMAIN}, timeout=90,
        description="Sous-domaines (crt.sh, Cert Spotter, HackerTarget) résolus : actifs/morts, wildcard, sensibles, takeover")
async def run(query: Query, client: httpx.AsyncClient) -> list[Result]:
    domain = query.value
    base = dict(module="subdomains", platform=f"Sous-domaines {domain}", category="info", domain="crt.sh",
                url=f"https://crt.sh/?q=%25.{domain}")
    sources, errors = await gather_sources(client, domain)
    if not sources:
        return [Result(**base, exists=None, error=" ; ".join(errors))]
    resolver = _resolver()
    hosts = pick(sources, domain)
    wildcard, resolved = await asyncio.gather(wildcard_ips(domain, resolver), resolve_all(hosts, resolver))
    data = summarize(domain, sources, list(resolved), wildcard)
    if errors:
        data["sources_en_echec"] = errors
    out = [Result(**base, exists=bool(data["count"]), data=data)]
    if data.get("takeover_candidats"):
        out.append(Result(module="subdomains", platform=f"Subdomain takeover possible {domain}", category="info",
                          exists=True, data={
                              "domain": domain, "candidats": data["takeover_candidats"],
                              "note": "CNAME vers un service tiers dont la cible n'existe plus (NXDOMAIN) : "
                                      "un tiers pourrait peut-être la réclamer. Vérification DNS seulement, "
                                      "aucun test HTTP : à confirmer à la main."}))
    return out

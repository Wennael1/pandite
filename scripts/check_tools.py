"""Contrôle des liens de la boîte à outils (app/resources/tools.json).

Pour chaque lien : statut HTTP, redirections, délai, détection d'un domaine parqué (hébergeur de parking,
page /lander, textes « domaine à vendre » sur une page courte). Écrit un rapport JSON daté dans data/
(dossier local, ignoré par git). tools.json n'est modifié qu'avec --apply : les liens morts ou parqués
reçoivent `status` et `checked_at`, les autres perdent un ancien marquage ; la page /outils les signale.

Usage : python -m scripts.check_tools [--apply] [--report data/tools_check.json] [--timeout 20]
Requêtes réelles vers ~120 sites : à lancer à la main, pas dans pytest.
"""
from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import json
import socket
import time
from pathlib import Path
from urllib.parse import urlsplit

import httpx

ROOT = Path(__file__).resolve().parent.parent
TOOLS_FILE = ROOT / "app" / "resources" / "tools.json"
REPORT_FILE = ROOT / "data" / "tools_check.json"

# Beaucoup de ces sites refusent les clients sans navigateur : on lit la page comme un navigateur ordinaire.
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"
HEADERS = {"User-Agent": UA, "Accept": "text/html,application/xhtml+xml,*/*;q=0.8", "Accept-Language": "fr,en;q=0.8"}
MAX_BODY = 300_000  # octets lus au plus par page
SMALL_PAGE = 60_000  # une page de parking est courte ; au-delà, un texte « à vendre » est sans doute une annonce

# Hébergeurs vers lesquels un domaine parqué ou à vendre redirige.
PARKING_HOSTS = (
    "sedo.com", "sedoparking.com", "parkingcrew.net", "bodis.com", "dan.com", "afternic.com",
    "hugedomains.com", "above.com", "undeveloped.com", "parklogic.com", "domainmarket.com",
    "buydomains.com", "atom.com", "squadhelp.com", "namebright.com", "uniregistry.com",
)
# Traces de scripts de parking dans la page.
PARKING_MARKERS = (
    "sedoparking", "parkingcrew", "bodis.com", "parklogic", "window.park", "domaincntrl",
    "afternic.com", "dan.com/buy-domain", "hugedomains.com", "above.com/marketplace",
)
# Textes typiques d'une page de domaine parqué ou expiré.
PARKING_PHRASES = (
    "this domain is for sale", "domain is for sale", "domain may be for sale", "buy this domain",
    "this domain is parked", "domain has expired", "this domain has expired", "domain name is for sale",
    "ce domaine est à vendre", "ce nom de domaine est à vendre", "domaine expiré", "renew this domain",
)

DEAD = "mort"
PARKED = "parqué"
OK = "ok"
BLOCKED = "bloqué"  # 401 / 403 / 429 : anti-robot, le site existe sans doute
ERROR = "erreur"  # 5xx, erreur TLS, connexion refusée : peut-être passager
TIMEOUT = "délai"
FLAGGED = (DEAD, PARKED)  # seuls ces états sont reportés dans tools.json par --apply


def _host(url: str) -> str:
    host = (urlsplit(url).hostname or "").lower().rstrip(".")
    return host[4:] if host.startswith("www.") else host


def _on(host: str, domains) -> bool:
    return any(host == d or host.endswith("." + d) for d in domains)


def parking_signals(final_url: str, body: str) -> list[str]:
    """Raisons de croire que la page est celle d'un domaine parqué (liste vide sinon)."""
    reasons = []
    host = _host(final_url)
    if _on(host, PARKING_HOSTS):
        reasons.append(f"redirige vers {host}")
    if urlsplit(final_url).path.rstrip("/").lower() == "/lander":
        reasons.append("page /lander")
    text = body.lower()
    if len(body) < SMALL_PAGE:
        reasons += [f"script « {m} »" for m in PARKING_MARKERS if m in text]
        reasons += [f"texte « {p} »" for p in PARKING_PHRASES if p in text]
    return reasons


def classify(status: int, final_url: str, body: str) -> tuple[str, list[str]]:
    reasons = parking_signals(final_url, body)
    if reasons:
        return PARKED, reasons
    if status in (404, 410):
        return DEAD, [f"HTTP {status}"]
    if status in (401, 403, 429):
        return BLOCKED, [f"HTTP {status}"]
    if status >= 400:
        return ERROR, [f"HTTP {status}"]
    return OK, []


async def _resolves(host: str) -> bool:
    try:
        await asyncio.get_running_loop().getaddrinfo(host, None)
        return True
    except socket.gaierror:
        return False


async def check_url(client: httpx.AsyncClient, url: str, timeout: float, resolves=_resolves) -> dict:
    t0 = time.perf_counter()
    entry: dict = {"url": url}
    try:
        async with client.stream("GET", url, headers=HEADERS, timeout=timeout) as resp:
            chunks, size = [], 0
            async for chunk in resp.aiter_bytes():
                chunks.append(chunk)
                size += len(chunk)
                if size >= MAX_BODY:
                    break
            body = b"".join(chunks).decode(resp.encoding or "utf-8", errors="replace")
            final = str(resp.url)
            entry["http_status"] = resp.status_code
            entry["redirects"] = [str(r.url) for r in resp.history]
            entry["final_url"] = final
            entry["state"], entry["reasons"] = classify(resp.status_code, final, body)
            if _host(final) != _host(url):
                entry["other_domain"] = True
    except httpx.TimeoutException:
        entry["state"], entry["reasons"] = TIMEOUT, [f"pas de réponse en {timeout:g} s"]
    except httpx.ConnectError as exc:
        host = urlsplit(url).hostname or ""
        if not await resolves(host):
            entry["state"], entry["reasons"] = DEAD, [f"domaine introuvable ({host})"]
        else:
            entry["state"], entry["reasons"] = ERROR, [f"connexion impossible : {exc}".strip()]
    except httpx.TooManyRedirects:
        entry["state"], entry["reasons"] = ERROR, ["trop de redirections"]
    except httpx.HTTPError as exc:
        entry["state"], entry["reasons"] = ERROR, [f"{type(exc).__name__} : {exc}".strip()]
    entry["seconds"] = round(time.perf_counter() - t0, 2)
    return entry


def iter_tools(catalog: dict):
    for category in catalog["categories"]:
        for tool in category["tools"]:
            yield category, tool


async def check_catalog(catalog: dict, client: httpx.AsyncClient, timeout: float = 20, concurrency: int = 12,
                        resolves=_resolves) -> dict[str, dict]:
    """Vérifie chaque URL distincte du catalogue ; renvoie {url: résultat}."""
    urls = list(dict.fromkeys(tool["url"] for _, tool in iter_tools(catalog)))
    limit = asyncio.Semaphore(concurrency)

    async def one(url):
        async with limit:
            return await check_url(client, url, timeout, resolves)

    return {r["url"]: r for r in await asyncio.gather(*(one(u) for u in urls))}


def build_report(catalog: dict, results: dict[str, dict], checked_at: str) -> dict:
    entries = []
    for category, tool in iter_tools(catalog):
        entries.append({"category": category["id"], "name": tool["name"], **results[tool["url"]]})
    summary: dict[str, int] = {}
    for e in entries:
        summary[e["state"]] = summary.get(e["state"], 0) + 1
    return {"checked_at": checked_at, "total": len(entries), "summary": summary, "results": entries}


def apply_marks(catalog: dict, results: dict[str, dict], checked_on: str) -> int:
    """Marque les liens morts / parqués, retire les marques devenues fausses. Renvoie le nombre marqué.

    Un lien injoignable pour une raison peut-être passagère (délai, 5xx, anti-robot) garde son état précédent."""
    marked = 0
    for _, tool in iter_tools(catalog):
        state = results[tool["url"]]["state"]
        if state in FLAGGED:
            tool["status"], tool["checked_at"] = state, checked_on
            marked += 1
        elif state == OK:
            tool.pop("status", None)
            tool.pop("checked_at", None)
    catalog["links_checked"] = checked_on
    return marked


async def main_async(args) -> dict:
    catalog = json.loads(args.tools.read_text(encoding="utf-8"))
    now = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
    async with httpx.AsyncClient(follow_redirects=True, max_redirects=10) as client:
        results = await check_catalog(catalog, client, timeout=args.timeout, concurrency=args.concurrency)
    report = build_report(catalog, results, now.isoformat())
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if args.apply:
        apply_marks(catalog, results, now.date().isoformat())
        args.tools.write_text(json.dumps(catalog, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--apply", action="store_true", help="marquer les liens morts / parqués dans tools.json")
    parser.add_argument("--tools", type=Path, default=TOOLS_FILE)
    parser.add_argument("--report", type=Path, default=REPORT_FILE)
    parser.add_argument("--timeout", type=float, default=20)
    parser.add_argument("--concurrency", type=int, default=12)
    args = parser.parse_args(argv)
    report = asyncio.run(main_async(args))
    print(f"{report['total']} liens vérifiés le {report['checked_at']} : "
          + ", ".join(f"{k} {v}" for k, v in sorted(report["summary"].items())))
    for e in report["results"]:
        if e["state"] != OK:
            print(f"  [{e['state']}] {e['category']} · {e['name']} · {e['url']} : {'; '.join(e['reasons'])}")
    print(f"Rapport : {args.report}" + (" ; tools.json mis à jour" if args.apply else ""))


if __name__ == "__main__":
    main()

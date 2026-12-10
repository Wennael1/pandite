"""Contrôle les liens publics de la boîte à outils et affiche le rapport sur stdout."""

from __future__ import annotations

import argparse
import asyncio
import json
import re
from collections import Counter
from html import unescape
from pathlib import Path

import httpx

from app.core.domains import registrable_domain

TOOLS_FILE = Path(__file__).resolve().parents[1] / "app" / "resources" / "tools.json"
TIMEOUT = 5
MAX_CONCURRENCY = 8
MAX_REDIRECTS = 5
MAX_BODY = 32 * 1024
HEADERS = {"User-Agent": "PANDITE-LinkChecker/1.0", "Accept-Encoding": "identity"}
PARKING_HOSTS = (
    "sedo.com", "sedoparking.com", "bodis.com", "dan.com", "afternic.com",
    "parkingcrew.com", "parkingcrew.net", "hugedomains.com",
)
TITLE = re.compile(r"<title\b[^>]*>(.*?)</title\s*>", re.IGNORECASE | re.DOTALL)
FOR_SALE = re.compile(r"\bdomain\s+(?:name\s+)?(?:is\s+)?for\s+sale\b", re.IGNORECASE)

OK = "ok"
MOVED = "redirection vers autre domaine"
CLIENT_ERROR = "4xx"
SERVER_ERROR = "5xx"
UNREACHABLE = "injoignable"
PARKED = "parqué"


def _parking_host(url: httpx.URL) -> bool:
    host = url.host.rstrip(".")
    return any(host == domain or host.endswith("." + domain) for domain in PARKING_HOSTS)


async def _html_title(response: httpx.Response) -> str:
    content_type = response.headers.get("content-type", "").lower()
    if content_type and "html" not in content_type:
        return ""
    body = bytearray()
    async for chunk in response.aiter_bytes(chunk_size=4096):
        body.extend(chunk[:MAX_BODY - len(body)])
        if len(body) >= MAX_BODY:
            break
    match = TITLE.search(body.decode(response.encoding or "utf-8", errors="replace"))
    return unescape(match[1]) if match else ""


def _http_state(status: int, original: httpx.URL, final: httpx.URL) -> str:
    if 400 <= status < 500:
        return CLIENT_ERROR
    if 500 <= status < 600:
        return SERVER_ERROR
    if registrable_domain(original.host.rstrip(".")) != registrable_domain(final.host.rstrip(".")):
        return MOVED
    return OK


async def check_url(client: httpx.AsyncClient, url: str) -> dict:
    try:
        # HEAD est indicatif. GET tranche si HEAD est refusé et permet de lire le titre.
        async with asyncio.timeout(TIMEOUT):
            await client.head(url, follow_redirects=False)
    except (httpx.RequestError, TimeoutError):
        pass

    original = target = httpx.URL(url)
    result = {"url": url}
    try:
        async with asyncio.timeout(TIMEOUT):
            for _ in range(MAX_REDIRECTS + 1):
                async with client.stream("GET", target, follow_redirects=False) as response:
                    result.update(http_status=response.status_code, final_url=str(response.url))
                    if response.next_request is not None:
                        target = response.next_request.url
                        if _parking_host(target):
                            return {**result, "state": PARKED, "reason": f"redirige vers {target.host}"}
                        continue
                    if FOR_SALE.search(await _html_title(response)):
                        return {**result, "state": PARKED, "reason": "titre de vente du domaine"}
                    return {**result, "state": _http_state(response.status_code, original, response.url)}
    except (httpx.RequestError, TimeoutError) as exc:
        return {**result, "state": UNREACHABLE, "reason": str(exc) or type(exc).__name__}
    return {**result, "state": UNREACHABLE, "reason": "trop de redirections"}


async def check_catalog(catalog: dict, client: httpx.AsyncClient) -> dict:
    tools = [(category["id"], tool) for category in catalog["categories"] for tool in category["tools"]]
    urls = dict.fromkeys(tool["url"] for _, tool in tools)
    limit = asyncio.Semaphore(MAX_CONCURRENCY)

    async def one(url):
        async with limit:
            return await check_url(client, url)

    checks = await asyncio.gather(*(one(url) for url in urls))
    by_url = dict(zip(urls, checks))
    results = [{"category": category, "name": tool["name"], **by_url[tool["url"]]} for category, tool in tools]
    return {"total": len(results), "summary": dict(Counter(entry["state"] for entry in results)), "results": results}


async def _report() -> dict:
    catalog = json.loads(TOOLS_FILE.read_text(encoding="utf-8"))
    async with httpx.AsyncClient(headers=HEADERS, timeout=TIMEOUT) as client:
        return await check_catalog(catalog, client)


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="afficher le rapport au format JSON")
    args = parser.parse_args(argv)
    report = asyncio.run(_report())
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return
    print(f"{report['total']} liens vérifiés — " +
          ", ".join(f"{state} {count}" for state, count in sorted(report["summary"].items())))
    for entry in report["results"]:
        if entry["state"] == OK:
            continue
        detail = " · ".join(str(entry[key]) for key in ("http_status", "final_url", "reason") if key in entry)
        print(f"[{entry['state']}] {entry['name']} · {entry['url']} · {detail}")


if __name__ == "__main__":
    main()

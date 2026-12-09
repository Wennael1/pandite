"""Connexion directe à une adresse publique épinglée, avec le nom d'origine pour TLS et HTTP."""
import asyncio
import ipaddress
import socket
from contextlib import asynccontextmanager

import httpx


class PublicURLRejected(ValueError):
    pass


async def _public_addresses(host: str, port: int) -> list[str]:
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise PublicURLRejected("adresse refusée : serveur public introuvable") from exc
    addresses = list(dict.fromkeys(ipaddress.ip_address(info[4][0].split("%")[0]) for info in infos))
    for address in addresses:
        effective = getattr(address, "ipv4_mapped", None) or address
        if not effective.is_global or effective.is_multicast or getattr(effective, "is_site_local", False):
            raise PublicURLRejected("adresse refusée : elle ne pointe pas vers un serveur public")
    if not addresses:
        raise PublicURLRejected("adresse refusée : serveur public introuvable")
    return [str(address) for address in addresses]


async def is_public_host(host: str) -> bool:
    try:
        await _public_addresses(host, 443)
    except PublicURLRejected:
        return False
    return True


@asynccontextmanager
async def public_stream(raw_url: str, *, headers: dict[str, str], timeout: float):
    try:
        url = httpx.URL(raw_url)
    except httpx.InvalidURL as exc:
        raise PublicURLRejected("adresse invalide") from exc
    if url.scheme not in ("http", "https") or not url.host or url.userinfo:
        raise PublicURLRejected("adresse invalide (http ou https attendu, sans identifiants)")
    host = url.raw_host.decode("ascii")
    port = url.port or (443 if url.scheme == "https" else 80)
    addresses = await _public_addresses(host, port)
    # Un client par saut évite les connexions réutilisées entre deux noms d'hôte sur la même IP.
    async with httpx.AsyncClient(trust_env=False, timeout=timeout) as client:
        for address in addresses:
            request = client.build_request(
                "GET", url.copy_with(host=address), headers={**headers, "Host": url.netloc.decode("ascii")},
                extensions={"sni_hostname": host},
            )
            try:
                response = await client.send(request, stream=True, follow_redirects=False)
            except (httpx.ConnectError, httpx.ConnectTimeout):
                if address == addresses[-1]:
                    raise
                continue
            try:
                yield response
            finally:
                await response.aclose()
            return

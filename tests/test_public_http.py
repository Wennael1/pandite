"""Vérifie hors ligne l'IP remise au transport HTTP et le nom conservé pour TLS."""
import asyncio
import socket

import pytest
from httpcore._backends.auto import AutoBackend

from app.core import icons, imint
from app.core.public_http import PublicURLRejected


@pytest.mark.parametrize("download", ["icon", "image"])
@pytest.mark.parametrize("redirect", [False, True])
def test_download_dials_only_pinned_public_ip(monkeypatch, download, redirect):
    resolved = []
    connections = []
    requests = []
    tls = []
    body = b"\x89PNG\r\n\x1a\n"

    class Stream:
        async def read(self, max_bytes, timeout=None):
            if redirect:
                return (b"HTTP/1.1 302 Found\r\nLocation: https://private.example/image.png\r\n"
                        b"Content-Length: 0\r\n\r\n")
            return b"HTTP/1.1 200 OK\r\nContent-Type: image/png\r\nContent-Length: 8\r\n\r\n" + body

        async def write(self, data, timeout=None):
            requests.append(data)

        async def start_tls(self, ssl_context, server_hostname=None, timeout=None):
            tls.append(server_hostname)
            assert ssl_context.check_hostname
            return self

        async def aclose(self):
            pass

        def get_extra_info(self, info):
            return None

    async def connect_tcp(self, host, port, **kwargs):
        connections.append((host, port))
        return Stream()

    monkeypatch.setattr(AutoBackend, "connect_tcp", connect_tcp)
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:8080")

    async def go():
        async def resolve(host, port, **kwargs):
            # Si l'hôte est résolu une seconde fois, la réponse a changé.
            address = "93.184.216.34" if host == "public.example" and host not in resolved else "127.0.0.1"
            resolved.append(host)
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, port))]

        monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", resolve)
        url = "https://public.example:8443/image.png"
        if redirect:
            with pytest.raises(PublicURLRejected):
                if download == "icon":
                    await icons._fetch(url, 20)
                else:
                    await imint.fetch_image(url)
        elif download == "icon":
            assert await icons._fetch(url, 20) == (url, body)
        else:
            assert await imint.fetch_image(url) == body

    asyncio.run(go())
    assert resolved == (["public.example", "private.example"] if redirect else ["public.example"])
    assert connections == [("93.184.216.34", 8443)]
    assert tls == ["public.example"]
    assert b"Host: public.example:8443\r\n" in requests[0]

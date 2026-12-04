"""user-scanner : conversion hors ligne + test réel sans faux positif."""
import asyncio

import httpx
import pytest
from user_scanner.core.result import Result as USResult

from app.core.inputs import parse_input
from app.modules import user_scanner as us


def test_shared_ssl_context_and_fast_clients():
    """Sans contexte partagé, chaque client rechargeait les certificats (~0,3 s) dans la boucle asyncio."""
    import time

    from app.core.http import SSL_CONTEXT
    assert SSL_CONTEXT is not None
    t = time.perf_counter()
    clients = [httpx.AsyncClient() for _ in range(50)]
    assert time.perf_counter() - t < 1.0
    assert clients[0]._transport._pool._ssl_context is clients[1]._transport._pool._ssl_context is SSL_CONTEXT
    explicit = httpx.Client(verify=False)  # un choix explicite n'est pas écrasé
    assert explicit._transport._pool._ssl_context is not SSL_CONTEXT


def test_loud_modules_never_run():
    assert us.CONFIG.allow_loud is False


def test_convert():
    taken = us.convert(USResult.taken(site_name="Adobe", url="https://www.adobe.com", category="Pro"))
    assert taken.exists is True and taken.domain == "adobe.com" and taken.data["confidence"] == "à confirmer"
    assert us.convert(USResult.available(site_name="X")).exists is False
    assert us.convert(USResult.skipped(site_name="Netflix")) is None
    err = us.convert(USResult.error("", site_name="Y"))
    assert err.exists is None and "sans détail" in err.error
    timeout = us.convert(USResult.error(httpx.ReadTimeout(""), site_name="Z"))
    assert timeout.error == "ReadTimeout"  # le type de l'exception au lieu d'un message vide


@pytest.mark.live
def test_live_fake_email_has_no_account():
    rs = asyncio.run(us.run(parse_input("zq.nobody.8812731.xx@gmail.com"), None))
    assert not [r.platform for r in rs if r.exists], "faux positif"
    answered = [r for r in rs if r.exists is not None]
    # seuil relatif : le nombre de sites qui répondent varie selon le réseau
    assert answered and sum(r.exists is False for r in answered) >= 0.4 * len(answered)

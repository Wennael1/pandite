"""Pages t.me simulées (balisage relevé le 2026-12-09), puis le site réel."""
import asyncio

import httpx
import pytest

from app.core.inputs import parse_input
from app.core.models import InputType
from app.modules import telegram


def lookup(value, handler=None):
    async def go():
        transport = httpx.MockTransport(handler) if handler else None
        async with httpx.AsyncClient(transport=transport) as client:
            return (await telegram.run(parse_input(value, InputType.USERNAME), client))[0]
    return asyncio.run(go())


def page(body: str) -> str:
    return f'<html><head><meta property="og:title" content="x"></head><body><div class="tgme_page">{body}</div></body></html>'


PERSON = page('''<div class="tgme_page_photo"><a href="tg://resolve?domain=panditezzq"><img class="tgme_page_photo_image" src="https://cdn1.telesco.pe/file/abc.jpg"></a></div>
<div class="tgme_page_title"><span dir="auto">Compte &amp; fictif</span></div>
<div class="tgme_page_extra">
  @panditezzq
</div>
<div class="tgme_page_description ">Écrire à compte.fictif@example.org<br/>aka zorbak_q</div>''')
CHANNEL = page('''<div class="tgme_page_title"><span dir="auto">Chaîne fictive</span></div>
<div class="tgme_page_extra">8 976 542 subscribers</div>
<div class="tgme_page_description" dir="auto">Une chaîne.</div>''')
ABSENT = page('''<div class="tgme_page_icon"></div><div class="tgme_page_description">
</div><div class="tgme_page_action"><a class="tgme_action_button_new" href="tg://resolve?domain=panditezzq">Send Message</a></div>''')


def test_person():
    result = lookup("panditezzq", lambda request: httpx.Response(200, text=PERSON))
    assert result.exists is True
    assert result.data["display_name"] == "Compte & fictif" and result.data["kind"] == "personne"
    assert result.data["avatar"] == "https://cdn1.telesco.pe/file/abc.jpg"
    assert result.data["bio"] == "Écrire à compte.fictif@example.org\naka zorbak_q"
    assert {(p.type, p.value) for p in result.pivots} == {(InputType.EMAIL, "compte.fictif@example.org"),
                                                         (InputType.USERNAME, "zorbak_q")}


def test_channel():
    result = lookup("panditezzq", lambda request: httpx.Response(200, text=CHANNEL))
    assert result.data["kind"] == "chaîne" and result.data["audience"] == 8976542


@pytest.mark.parametrize("response,exists", [
    (httpx.Response(200, text=ABSENT), False),
    (httpx.Response(200, text="<html>autre</html>"), None),
    (httpx.Response(429), None),
    (httpx.Response(302, headers={"Location": "https://telegram.org"}), None),
])
def test_tri_state(response, exists):
    assert lookup("panditezzq", lambda _: response).exists is exists


@pytest.mark.live
def test_live_telegram():
    found = lookup("telegram")
    assert found.exists is True and found.data["kind"] == "chaîne"
    assert lookup("panditezzq70851").exists is False

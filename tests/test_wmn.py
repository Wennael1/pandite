"""WhatsMyName : règle de décision (hors ligne) + validation réseau sur des sites fiables."""
import asyncio

import httpx
import pytest

from app.modules import wmn

SITE = {"name": "Ex", "e_code": 200, "e_string": "profile-header", "m_code": 404, "m_string": "Not found"}
SAME_CODE = {"name": "Ex2", "e_code": 200, "e_string": "profile-header", "m_code": 200, "m_string": "nobody here"}


@pytest.mark.parametrize("site,status,text,expected", [
    (SITE, 200, "<div class=profile-header>", (True, "haute")),
    (SITE, 404, "Not found", (False, None)),
    (SITE, 404, "page d'erreur différente", (False, None)),  # code d'absence distinct : suffit
    (SITE, 403, "Cloudflare", (None, None)),
    (SITE, 200, "profile-header ... Not found", (None, None)),  # signaux contradictoires
    (SAME_CODE, 200, "page sans aucun repère", (None, None)),  # code partagé : ne prouve rien (cas Reddit)
    (SAME_CODE, 200, "nobody here", (False, None)),
    ({**SITE, "protection": ["cloudflare"]}, 200, "profile-header", (True, "moyenne")),
])
def test_evaluate(site, status, text, expected):
    assert wmn.evaluate(site, status, text) == expected


def test_data_loaded():
    assert len(wmn.SITES) > 600
    assert {s["name"] for s in wmn.TOP_SITES} == wmn.TOP  # aucun nom de la liste simple n'est introuvable
    assert "Instagram" not in wmn.TOP  # signature cassée : faux négatif constaté le 2026-11-30
    assert "HudsonRock" not in {s["name"] for s in wmn.SITES}  # base de fuites : hors périmètre


# sites validés le 2026-11-30 : comptes connus -> présent, pseudos inventés -> absent
RELIABLE = ["GitHub (User)", "GitLab", "TikTok", "YouTube User2", "about.me"]


@pytest.mark.live
def test_live_reliable_sites():
    sites = [s for s in wmn.SITES if s["name"] in RELIABLE]

    async def go():
        async with httpx.AsyncClient() as c:
            known = [await wmn.check(s, s["known"][0], c, "t") for s in sites]
            fake = [await wmn.check(s, "zqxnobody88127", c, "t") for s in sites]
            return known, fake
    known, fake = asyncio.run(go())
    # jamais de mauvaise réponse ; un « inconnu » ponctuel (timeout réseau) est toléré
    assert not [r.platform for r in known if r.exists is False], "faux négatif"
    assert not [r.platform for r in fake if r.exists is True], "faux positif"
    answered = [r for r in known + fake if r.exists is not None]
    assert len(answered) >= len(sites), [(r.platform, r.error) for r in known + fake if r.exists is None]

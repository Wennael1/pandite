"""Wayback (renommage, archives) et extraction de texte de profil (hors ligne)."""
import asyncio

import pytest

from app.core import investigation as inv
from app.core.inputs import parse_input
from app.core.models import InputType, Pivot, Result
from app.core.profile_text import extract_aka, extract_emails
from app.modules import wayback


@pytest.mark.parametrize("text,emails", [
    ("Business inquiries : persona.exemple1987[at]gmail.com", ["persona.exemple1987@gmail.com"]),
    ("mail: jo (at) gmail [dot] com", ["jo@gmail.com"]),
    ("toot @persona@instance.example", []),          # identifiant fédivers, pas un email
    ("abuse@x.fr ok@domain-contact.org", []),         # adresse de rôle, relais whois
    ("Check my code at github.com/foo", []),          # « at » en toutes lettres : de la prose
    ("contact@persona-exemple.fr", ["contact@persona-exemple.fr"]),  # adresse générique, domaine perso : gardée
    ("contact@gmail.com info@ovh.net admin@monsite.wordpress.com", []),  # messagerie, hébergeur : écartées
    ("support@persona-exemple.fr", []),               # adresse de service : toujours écartée
])
def test_extract_emails(text, emails):
    assert extract_emails(text) == emails


def test_extract_aka():
    assert extract_aka("AKA Xx_EXEMPLE99_xX on reddit") == ["Xx_EXEMPLE99_xX"]
    assert extract_aka("a.k.a. persona42, alias: @nick_99") == ["persona42", "nick_99"]
    assert extract_aka("Powered by Akamai, fix aliasing bug") == []


def test_prefix_rows_keep_exact_username_only():
    rows = [("1", "https://www.tiktok.com/@oldnick42/video/1"), ("2", "https://www.tiktok.com/@oldnick42zz"),
            ("3", "https://www.tiktok.com/@OldNick42")]
    assert [ts for ts, _ in wayback.own_rows(rows, r"^/@([^/?#]+)", "oldnick42")] == ["1", "3"]


def test_tiktok_rename_detected_from_archived_page(monkeypatch):
    page = '{"uniqueId":"newnick42","nickname":"newnick42","signature":"L\u0027ennemi de la libert\u00e9","avatarLarger":"https:\u002F\u002Fp16\u002Fa.jpeg"}'

    async def cdx(client, prefix, limit=20):
        return [("20240115083000", "https://www.tiktok.com/@oldnick42/video/1234567890123456789")] if "tiktok" in prefix else []

    async def snapshot(client, ts, orig):
        return page
    monkeypatch.setattr(wayback.wayback, "cdx", cdx)
    monkeypatch.setattr(wayback.wayback, "snapshot", snapshot)
    rs = asyncio.run(wayback.run(parse_input("oldnick42", InputType.USERNAME), None))
    assert len(rs) == 1 and rs[0].data["renamed_to"] == "newnick42" and rs[0].data["first_seen"] == "15/01/2024"
    p = rs[0].pivots[0]
    assert (p.type, p.value, p.strong, p.domain) == (InputType.USERNAME, "newnick42", True, "tiktok.com")
    assert rs[0].data["avatar"] == "https://p16/a.jpeg"


def test_published_email_is_relaunched_but_guesses_are_not():
    q = parse_input("Xx_EXEMPLE99_xX", InputType.USERNAME)
    results = [Result(module="wayback", platform="Reddit (archive)", exists=True, data={},
                      pivots=[Pivot(type=InputType.EMAIL, value="persona.b@example.com", source="Wayback"),
                              Pivot(type=InputType.EMAIL, value="guess@gmail.com", source="devinette", strong=False)])]
    assert [p.value for p in inv.collect_email_pivots(q, results)] == ["persona.b@example.com"]


def test_direct_source_on_published_email_is_probable_not_confirmed():
    r = Result(module="gravatar", platform="Gravatar", exists=True, domain="gravatar.com",
               data={"_id": "g", "verified_by_gravatar": True, "_origin": "pivot", "_pivot_type": "email", "_pivot_strong": True,
                     "_pivot_source": "Wayback : email publié sur Reddit"})
    assert inv.confirm([r])["g"]["level"] == "probable"


def test_two_hop_chain_and_9gag_parsing():
    from app.core.registry import ModuleSpec
    from app.modules.ninegag import parse_profile
    page = 'x={\\"data\\":{\\"profile\\":{\\"userId\\":\\"1\\",\\"username\\":\\"nickc99\\",\\"fullName\\":\\"s\\",\\"about\\":\\"AKA Xx_EXEMPLE99_xX\\",\\"avatarUrl\\":\\"https:\\/\\/a\\/default-avatar\\/1.jpg\\"},'
    assert parse_profile(page)["about"] == "AKA Xx_EXEMPLE99_xX"

    async def user_mod(q, client):  # hop 1 : AKA ; hop 2 : email publié
        if q.value == "nickc99":
            return [Result(module="u", platform="9GAG", exists=True, domain="9gag.com",
                           pivots=[Pivot(type=InputType.USERNAME, value="Xx_EXEMPLE99_xX", source="AKA")])]
        return [Result(module="u", platform="Reddit (archive)", exists=True, domain="reddit.com",
                       pivots=[Pivot(type=InputType.EMAIL, value="persona.b@example.com", source="archive")])]

    async def email_mod(q, client):
        return [Result(module="e", platform="Gravatar", exists=True, domain="gravatar.com")]

    specs = {InputType.USERNAME: [ModuleSpec("u", frozenset({InputType.USERNAME}), user_mod)],
             InputType.EMAIL: [ModuleSpec("e", frozenset({InputType.EMAIL}), email_mod)]}

    async def go():
        orig = inv.modules_for
        inv.modules_for = lambda t, only=None: specs.get(t, [])
        try:
            q = parse_input("nickc99", InputType.USERNAME)
            return [ev async for ev in inv.investigate(q, specs[InputType.USERNAME], None)]
        finally:
            inv.modules_for = orig
    events = asyncio.run(go())
    launched = [p["value"] for p in events[-1].payload["pivots"]]
    assert launched == ["Xx_EXEMPLE99_xX", "persona.b@example.com"]
    vias = [r.via for e in events if e.kind == "module" for r in e.payload["results"] if r.via]
    assert any(v.startswith("email persona.b@example.com") for v in vias)

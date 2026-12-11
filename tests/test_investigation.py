"""Pivots et confirmation croisée (hors ligne)."""
import asyncio
import hashlib

from app.core import investigation as inv
from app.core.inputs import parse_input
from app.core.models import InputType, Pivot, Result
from app.core.registry import ModuleSpec


def R(module, platform, exists=True, domain=None, username=None, _id=None, pivots=(), origin=None,
      pivot_strong=None, pivot_domain=None, **data):
    data = {"_id": _id or f"{module}-{platform}-{username}", **data}
    if username:
        data["username"] = username
    if origin:
        data["_origin"] = origin
    if origin == "pivot":
        data.update(_pivot_strong=pivot_strong, _pivot_domain=pivot_domain, _pivot_source="test")
    return Result(module=module, platform=platform, exists=exists, domain=domain, data=data, pivots=list(pivots))


def test_base_domain():
    assert inv.base_domain("www.github.com") == "github.com"
    assert inv.base_domain("gist.github.com") == "github.com"
    assert inv.base_domain("www.bbc.co.uk") == "bbc.co.uk"
    assert inv.base_domain("twitter.com") == inv.base_domain("x.com") == "x.com"
    assert inv.base_domain("foo.github.io") != inv.base_domain("bar.github.io")


def test_local_part_pivot():
    assert inv.email_local_pivot(parse_input("jean.dupont42@gmail.com")).value == "jean.dupont42"
    assert inv.email_local_pivot(parse_input("contact@exemple.fr")) is None  # générique
    assert inv.email_local_pivot(parse_input("jd@gmail.com")) is None  # trop court
    p = inv.email_local_pivot(parse_input("jean.dupont+promo@gmail.com"))
    assert p.value == "jean.dupont" and p.strong is False


def test_collect_pivots_strong_first_dedup_cap():
    q = parse_input("someone.long@example.com")
    piv = lambda v, strong=True: Pivot(type=InputType.USERNAME, value=v, source="t", strong=strong)
    results = [R("gravatar", "Gravatar", pivots=[piv("Alpha"), piv("alpha"), piv("beta"), piv("c1"), piv("d1"), piv("e1")]),
               R("x", "Absent", exists=False, pivots=[piv("ignored")])]
    got = [p.value for p in inv.collect_pivots(q, results)]
    assert got == ["Alpha", "beta", "c1", "d1"]  # doublon retiré, pas de pivot d'un résultat absent, 4 max
    assert "someone.long" not in got  # le début d'adresse (faible) passe après les pivots fiables


def lv(results):
    return {k: v["level"] for k, v in inv.confirm(results).items()}


def test_email_source_never_confirms_guessed_username():
    # faille trouvée par le débat : user_scanner (sans pseudo) « confirmait » n'importe quel pseudo deviné
    c = lv([R("user_scanner", "GitHub", domain="github.com", origin="email", _id="u"),
            R("wmn · johnsmith", "GitHub (User)", domain="github.com", username="johnsmith",
              origin="pivot", pivot_strong=False, _id="w")])
    assert c["w"] == "possible"
    c = lv([R("ghunt", "Google", domain="google.com", origin="email", _id="g"),
            R("wmn · johnsmith", "YouTube", domain="google.com", username="johnsmith",
              origin="pivot", pivot_strong=False, _id="w")])
    assert c["g"] == "confirmé" and c["w"] == "possible"


def test_gravatar_verified_vs_unverified():
    c = lv([R("gravatar", "X", domain="x.com", username="beaulebens", origin="email", verified_by_gravatar=True, _id="g"),
            R("wmn · beaulebens", "X", domain="x.com", username="beaulebens", origin="pivot",
              pivot_strong=True, pivot_domain="x.com", _id="w"),
            R("gravatar", "Mastodon", domain="mastodon.social", username="b", origin="email",
              verified_by_gravatar=False, _id="u")])
    assert c["g"] == "confirmé" and c["w"] == "confirmé" and c["u"] == "probable"


def test_two_email_sources_confirm_each_other():
    c = lv([R("user_scanner", "Dropbox", domain="dropbox.com", origin="email", _id="u"),
            R("gravatar", "Dropbox", domain="dropbox.com", origin="email", verified_by_gravatar=True, _id="x")])
    assert c["u"] == "confirmé" and c["x"] == "confirmé"
    assert lv([R("user_scanner", "Adobe", domain="adobe.com", origin="email", _id="a")])["a"] == "possible"


def test_same_username_two_modules_is_probable_not_confirmed():
    c = lv([R("wmn", "GitHub", domain="github.com", username="beau", origin="username", _id="a"),
            R("maigret", "GitHub", domain="github.com", username="beau", origin="username", _id="b"),
            R("maigret", "GitHub", domain="github.com", username="other", origin="username", _id="c")])
    assert c["a"] == "probable" and c["b"] == "probable" and c["c"] == "possible"


def test_shared_profile_or_api_host_is_one_source():
    wmn = R("wmn", "GitLab", domain="gitlab.com", username="alias_fictif", _id="wmn")
    dedicated = R("gitlab", "GitLab", domain="gitlab.com", username="alias_fictif", _id="gitlab")
    wmn.url = "http://www.gitlab.com/Alias_Fictif/?ref=test#bio"
    dedicated.url = "https://gitlab.com/alias_fictif"
    assert set(lv([wmn, dedicated]).values()) == {"possible"}
    dedicated.url = "https://gitlab.com/users/alias_fictif"
    wmn.evidence_url = "https://gitlab.com/api/v4/users?username=alias_fictif"
    dedicated.evidence_url = "https://gitlab.com/api/v4/users/1234"
    assert set(lv([wmn, dedicated]).values()) == {"possible"}
    dedicated.evidence_url = "https://registre-fictif.test/api/users/1234"
    assert set(lv([wmn, dedicated]).values()) == {"probable"}


def test_lastpass_alone_stays_possible():
    lastpass = R("lastpass", "LastPass", domain="lastpass.com", origin="email", _id="lp")
    lastpass.availability = "taken"
    assert lv([lastpass]) == {"lp": "possible"}


def test_availability_check_is_never_sole_support():
    c = lv([R("wmn", "X", domain="x.com", username="beau", origin="username", _availability_only=True, _id="a"),
            R("maigret", "X", domain="x.com", username="beau", origin="username", _availability_only=True, _id="b")])
    assert c["a"] == "possible" and c["b"] == "possible"


def test_same_account_as_confirmed_anchor():
    # pivot fort déclaré pour x.com, mais trouvé sur github.com : confirmé seulement si GitHub est aussi déclaré
    c = lv([R("gravatar", "GitHub", domain="github.com", username="beaulebens", origin="email", verified_by_gravatar=True, _id="g"),
            R("wmn · beaulebens", "GitHub (User)", domain="github.com", username="beaulebens", origin="pivot",
              pivot_strong=True, pivot_domain="x.com", _id="w"),
            R("wmn · beaulebens", "Vimeo", domain="vimeo.com", username="beaulebens", origin="pivot",
              pivot_strong=True, pivot_domain="x.com", _id="v")])
    assert c["w"] == "confirmé" and c["v"] == "possible"


def test_infra_and_absent_are_not_accounts():
    c = lv([R("dns_mx", "DNS x", domain="x.com", origin="domain", _id="d"),
            R("wmn", "Vimeo", exists=False, domain="vimeo.com", _id="n")])
    assert c == {}


def test_investigate_relaunches_pivots():
    async def email_mod(q, client):
        return [R("fake_email", "Site", domain="site.com", _id="e",
                  pivots=[Pivot(type=InputType.USERNAME, value="pseudo1", source="fake")])]

    async def user_mod(q, client):
        return [Result(module="fake_user", platform="Site", exists=True, domain="site.com")]

    email_spec = ModuleSpec("fake_email", frozenset({InputType.EMAIL}), email_mod)
    user_spec = ModuleSpec("fake_user", frozenset({InputType.USERNAME}), user_mod)

    async def go():
        orig = inv.modules_for
        inv.modules_for = lambda t, only=None: [user_spec] if t is InputType.USERNAME else []
        try:
            return [ev async for ev in inv.investigate(parse_input("x1@nowhere.invalid"), [email_spec], None)]
        finally:
            inv.modules_for = orig

    events = asyncio.run(go())
    kinds = [e.kind for e in events]
    assert kinds[0] == "module" and "pivots" in kinds and kinds[-1] == "confirm"
    relaunched = [r for e in events if e.kind == "module" for r in e.payload["results"] if r.via]
    assert relaunched and relaunched[0].via.startswith("pseudo pseudo1")
    # pivot fort sans plateforme d'origine, seul soutien = une source sans pseudo : (d) -> possible
    assert relaunched[0].confirmation == "possible"


def test_pivot_ancestry_follows_two_hops_and_manual_relanches(monkeypatch):
    async def lookup(q, client):
        labels = {"origine_fictive": (InputType.USERNAME, "alias_fictif"),
                  "alias_fictif": (InputType.EMAIL, "alias@exemple.invalid")}
        pivots = [Pivot(type=labels[q.value][0], value=labels[q.value][1], source="profil fictif")] if q.value in labels else []
        return [Result(module="fictif", platform="Exemple", domain="exemple.invalid", exists=True,
                       data={"username": q.value}, pivots=pivots)]

    spec = ModuleSpec("fictif", frozenset({InputType.USERNAME, InputType.EMAIL}), lookup)
    monkeypatch.setattr(inv, "modules_for", lambda *_: [spec])

    async def run(value, **kwargs):
        return [event async for event in inv.investigate(parse_input(value), [spec], None, **kwargs)]

    events = asyncio.run(run("origine_fictive"))
    root, child, grandchild = [r for e in events if e.kind == "module" for r in e.payload["results"]]
    root_key, child_key = root.data["_key"], child.data["_key"]
    assert child.ancestor_keys == [root_key]
    assert grandchild.ancestor_keys == [root_key, child_key]
    pivots = events[-1].payload["pivots"]
    assert [p["ancestor_keys"] for p in pivots] == [[root_key], [root_key, child_key]]
    manual = asyncio.run(run("alias_fictif", hypothesis=True, ancestor_keys=[root_key]))
    assert manual[0].payload["results"][0].ancestor_keys == [root_key]
    assert manual[-1].payload["proposed_pivots"][0]["ancestor_keys"] == [root_key, child_key]


def test_gravatar_only_relaunches_verified_accounts():
    from app.modules.gravatar import pivots as gpivots
    entry = {"preferredUsername": "alice",
             "accounts": [
                 {"name": "X", "domain": "x.com", "username": "alice_x", "verified": True},
                 {"name": "GitHub", "domain": "github.com", "username": "alice_git"},
                 {"name": "Vimeo", "domain": "vimeo.com", "username": "alice_v", "verified": "false"},
             ]}
    q = parse_input("alice.example@example.com")
    rows = [R("gravatar", "Gravatar", pivots=gpivots(entry), origin="email", _id="g")]
    got = inv.collect_pivots(q, rows)
    assert [(p.value, p.domain) for p in got] == [("alice_x", "x.com")]
    assert [p.value for p in inv.proposed_pivots(q, rows)] == ["alice", "alice_git", "alice_v", "alice.example"]
    assert lv(rows)["g"] == "possible"


def _run_with(email_results, user_results, *, hypothesis=False):
    async def email_mod(q, client):
        return email_results

    async def user_mod(q, client):
        return [r.model_copy(deep=True) for r in user_results]

    email_spec = ModuleSpec("fake_email", frozenset({InputType.EMAIL}), email_mod)
    user_spec = ModuleSpec("fake_user", frozenset({InputType.USERNAME}), user_mod)

    async def go():
        orig = inv.modules_for
        inv.modules_for = lambda t, only=None: [user_spec] if t is InputType.USERNAME else []
        try:
            q = parse_input("jean.dupont42@nowhere.invalid")
            return [ev async for ev in inv.investigate(q, [email_spec], None, hypothesis=hypothesis)]
        finally:
            inv.modules_for = orig
    return asyncio.run(go())


def test_relaunch_only_shows_found_and_counts_the_rest():
    pivot = Pivot(type=InputType.USERNAME, value="autre_pseudo", source="profil vérifié")
    events = _run_with([R("fake_email", "Source", pivots=[pivot])],
                       [Result(module="fake_user", platform="A", exists=True, domain="a.com"),
                            Result(module="fake_user", platform="B", exists=False, domain="b.com"),
                            Result(module="fake_user", platform="C", exists=None, domain="c.com")])
    shown = [r for e in events if e.kind == "module" for r in e.payload["results"] if r.via]
    assert [r.platform for r in shown] == ["A"]
    pivot = events[-1].payload["pivots"][0]
    assert pivot["value"] == "autre_pseudo" and pivot["strong"] is True
    assert events[-1].payload["proposed_pivots"][0]["value"] == "jean.dupont42"
    assert pivot["counts"] == {"found": 1, "notfound": 1, "unknown": 1, "total": 3}


def test_investigation_keeps_already_computed_exact_avatar_hash(monkeypatch):
    from app.core.avatars import AvatarHash

    domains = ("source-a.invalid", "source-b.invalid")
    urls = [f"https://{domain}/avatar.png" for domain in domains]
    sha256 = "1" * 64

    async def fingerprint(urls_to_hash):
        assert list(urls_to_hash) == urls
        return {url: AvatarHash(sha256, "2" * 32) for url in urls}

    monkeypatch.setattr(inv, "fingerprint_urls", fingerprint)
    events = _run_with([R("fake_email", name, domain=domain, avatar=url, _id=name)
                        for name, domain, url in zip(("A", "B"), domains, urls)], [])
    results = [r for event in events if event.kind == "module" for r in event.payload["results"]]
    assert [r.data["_avatar_sha256"] for r in results] == [sha256, sha256]
    assert all("2" * 32 not in str(r.data) for r in results)


def test_failed_pivot_producer_marks_investigation_incomplete():
    events = _run_with([Result(module="gravatar", platform="gravatar", exists=None, error="timeout (20s)")], [])
    assert events[-1].payload["incomplete"] == ["gravatar"]


def test_get_with_retry_retries_once():
    import httpx

    from app.core.http import get_with_retry
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(503 if len(calls) == 1 else 200, text="ok")

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            return await get_with_retry(c, "https://example.test/")
    assert asyncio.run(go()).status_code == 200 and len(calls) == 2


def test_ghunt_only_supports_google_results_and_store_links_are_not_platforms():
    from app.modules.user_scanner import _host
    assert _host("https://play.google.com/store/apps/details?id=com.babbel") is None
    c = lv([R("ghunt", "Google (GHunt)", domain="google.com", origin="email", _id="g"),
            R("user_scanner", "Babbel", domain="google.com", origin="email", _id="b"),
            R("user_scanner", "Google", domain="google.com", origin="email", _id="y")])
    assert c["b"] == "possible" and c["y"] == "confirmé"


def test_breach_requires_an_independent_account_signal():
    alone = R("xposedornot", "Adobe", domain="adobe.com", origin="email", breach_only=True, _id="x")
    assert lv([alone])["x"] == "non corroboré"
    supported = R("gravatar", "Adobe", domain="adobe.com", origin="email", verified_by_gravatar=True, _id="g")
    assert lv([alone, supported]) == {"x": "confirmé", "g": "confirmé"}


def test_user_scanner_availability_is_not_confirmed_by_breach_or_pivot():
    from user_scanner.core.result import Result as ScannerResult

    from app.modules.user_scanner import convert

    disqus = convert(ScannerResult.taken(site_name="Disqus", url="https://disqus.com"))
    disqus.data.update(_id="u", _origin="email")
    breach = R("xposedornot", "Disqus (2017)", domain="disqus.com", origin="email", breach_only=True, _id="x")
    assert lv([disqus]) == {"u": "possible"}
    assert lv([disqus, breach]) == {"u": "possible", "x": "non corroboré"}

    disqus.module += " · fictif@example.test"
    disqus.data.update(_origin="pivot", _pivot_strong=True, _pivot_type="email", _pivot_domain="disqus.com")
    assert lv([disqus]) == {"u": "possible"}


def test_keybase_proof_requires_an_attached_profile():
    proof = R("keybase", "GitHub", domain="github.com", username="alice_git", origin="username",
              keybase_proof=True, keybase_username="alice", _id="p")
    other = R("wmn", "GitHub", domain="github.com", username="alice_git", origin="username", _id="w")
    profile = R("keybase", "Keybase", domain="keybase.io", username="alice", origin="username",
                _lookup_username="ALICE", _id="k")
    assert lv([proof, other]) == {"p": "possible", "w": "possible"}
    assert lv([proof, other, profile]) == {"p": "confirmé", "w": "confirmé", "k": "possible"}
    profile.data.update(_origin="pivot", _pivot_strong=True, _pivot_domain="x.com")
    assert lv([proof, other, profile])["w"] == "possible"
    profile.data["_pivot_domain"] = "keybase.io"
    assert lv([proof, other, profile])["w"] == "confirmé"
    profile.data["_pivot_strong"] = False
    assert lv([proof, other, profile])["w"] == "possible"


def test_guess_never_runs_automatically_or_becomes_an_anchor():
    guess = Pivot(type=InputType.USERNAME, value="suggestion", source="profil déclaratif", strong=False)
    email = R("gravatar", "Gravatar", domain="gravatar.com", pivots=[guess])
    events = _run_with([email], [])
    assert [e.kind for e in events] == ["module", "confirm"]
    assert {p["value"] for p in events[-1].payload["proposed_pivots"]} == {"suggestion", "jean.dupont42"}

    strong = Pivot(type=InputType.USERNAME, value="autre_pseudo", source="profil")
    email = R("gravatar", "GitHub", domain="github.com", verified_by_gravatar=True, pivots=[strong])
    events = _run_with([email], [], hypothesis=True)
    assert [e.kind for e in events] == ["module", "confirm"]
    assert email.confirmation == "possible" and not email.pivots[0].strong


def test_gravatar_hash_of_searched_email_confirms_account():
    hashes = inv.email_gravatar_hashes(parse_input("compte.fictif@example.org"))
    md5 = hashlib.md5(b"compte.fictif@example.org").hexdigest()
    assert md5 in hashes and inv.email_gravatar_hashes(parse_input("panditezzq")) == frozenset()
    proposed = dict(origin="pivot", pivot_strong=False, domain="hub.docker.com", username="panditezzq", _id="d")
    match = R("docker_hub · panditezzq", "Docker Hub", gravatar_hash=md5, **proposed)
    assert inv.confirm([match], email_hashes=hashes)["d"]["level"] == "confirmé"
    other = R("docker_hub · panditezzq", "Docker Hub", gravatar_hash="0" * 32, **proposed)
    assert inv.confirm([other], email_hashes=hashes)["d"]["level"] == "possible"

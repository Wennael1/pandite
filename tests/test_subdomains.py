"""Sous-domaines : fusion des sources, résolution, wildcard, sensibles, takeover (hors ligne, DNS simulé)."""
import asyncio

import dns.resolver
import httpx
import pytest

from app.core import store
from app.core.inputs import parse_input
from app.modules import subdomains as sd


@pytest.fixture(autouse=True)
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "pandite.db")


def test_sensitive_tags_on_own_part_only():
    assert sd.sensitive_tags("dev-api2.ex.com", "ex.com") == ["dev", "api"]
    assert sd.sensitive_tags("www.ex.com", "ex.com") == []
    assert sd.sensitive_tags("shop.admin.ex.com", "ex.com") == ["admin"]
    assert sd.sensitive_tags("devops.ex.com", "ex.com") == []  # mot entier seulement


def test_third_party_services():
    assert sd.third_party("foo.github.io.") == "GitHub Pages"
    assert sd.third_party("x.herokuapp.com") == "Heroku"
    assert sd.third_party("b.s3.amazonaws.com") == "Amazon S3"
    assert sd.third_party("site.azurewebsites.net") == "Azure App Service"
    assert sd.third_party("lb.example.net") is None and sd.third_party(None) is None


def test_parsers_keep_only_domain_hosts():
    rows = [{"name_value": "*.ex.com\nmail.ex.com\nbob@ex.com\nother.org"}, {"name_value": "EX.com"}]
    assert sd.parse_crtsh(rows, "ex.com") == {"mail.ex.com"}  # « *.ex.com » -> apex, écarté
    cs = [{"dns_names": ["*.dev.ex.com", "ex.com", "api.ex.com", "evil-ex.com"]}]
    assert sd.parse_certspotter(cs, "ex.com") == {"dev.ex.com", "api.ex.com"}
    assert sd.parse_certspotter({"code": "rate_limited"}, "ex.com") == set()
    assert sd.parse_hostsearch_lines(["a.ex.com → 1.2.3.4", "b.ex.com"], "ex.com") == {"a.ex.com", "b.ex.com"}


def test_pick_sensitive_then_multi_source_then_short():
    src = {"a": {"www.ex.com", "zz.long.ex.com", "jenkins.ex.com"}, "b": {"www.ex.com", "blog.ex.com"}}
    assert sd.pick(src, "ex.com", 3) == ["jenkins.ex.com", "www.ex.com", "blog.ex.com"]


# --- DNS simulé ---
class _Rec:
    def __init__(self, text):
        self.text = text
        self.target = dns.name.from_text(text)

    def to_text(self):
        return self.text


class _Ans(list):
    def __init__(self, recs, canon):
        super().__init__(_Rec(r) for r in recs)
        self.canonical_name = dns.name.from_text(canon)


class FakeResolver:
    """zone : {(nom, type): [valeurs]} ; cname : {nom: cible} ; nx : noms inexistants."""

    def __init__(self, a=None, cname=None, nx=(), wildcard=None):
        self.a, self.cname, self.nx, self.wildcard = a or {}, cname or {}, set(nx), wildcard

    async def resolve(self, name, rtype):
        if rtype == "CNAME":
            if name in self.cname:
                return _Ans([self.cname[name]], name)
            raise dns.resolver.NXDOMAIN if name in self.nx else dns.resolver.NoAnswer
        target = self.cname.get(name, name)
        if name.startswith("osint-") and self.wildcard and rtype == "A":
            return _Ans(self.wildcard, name)
        if (target, rtype) in self.a:
            return _Ans(self.a[(target, rtype)], target)
        if name in self.nx or target in self.nx:
            raise dns.resolver.NXDOMAIN
        raise dns.resolver.NoAnswer


def test_resolve_host_alive_dead_and_dangling():
    r = FakeResolver(a={("www.ex.com", "A"): ["1.2.3.4"], ("ex.github.io", "A"): ["5.6.7.8"]},
                     cname={"blog.ex.com": "ex.github.io", "old.ex.com": "gone.herokuapp.com"},
                     nx={"dead.ex.com", "gone.herokuapp.com"})
    run = lambda h: asyncio.run(sd.resolve_host(h, r))
    assert run("www.ex.com") == {"host": "www.ex.com", "status": "actif", "ips": ["1.2.3.4"], "cname": None, "dangling": False}
    assert run("blog.ex.com")["cname"] == "ex.github.io"
    assert run("dead.ex.com")["status"] == "mort" and not run("dead.ex.com")["dangling"]
    old = run("old.ex.com")
    assert old["status"] == "mort" and old["dangling"] and old["cname"] == "gone.herokuapp.com"


def test_wildcard_detection():
    assert asyncio.run(sd.wildcard_ips("ex.com", FakeResolver(wildcard=["9.9.9.9"]))) == ["9.9.9.9"]
    assert asyncio.run(sd.wildcard_ips("ex.com", FakeResolver(nx={"x"}))) == []


def test_run_merges_sources_and_flags_takeover(monkeypatch):
    def handler(req):
        if req.url.host == "crt.sh":
            return httpx.Response(200, json=[{"name_value": "www.ex.com\nold.ex.com"}])
        if req.url.host == "api.certspotter.com":
            assert req.url.params["include_subdomains"] == "true" and req.url.params["expand"] == "dns_names"
            return httpx.Response(200, json=[{"dns_names": ["dev.ex.com", "www.ex.com"]}])
        if req.url.host == "api.hackertarget.com":
            return httpx.Response(200, text="API count exceeded - Increase Quota with Membership")
        return httpx.Response(404)

    fake = FakeResolver(a={("www.ex.com", "A"): ["1.2.3.4"], ("dev.ex.com", "A"): ["9.9.9.9"]},
                        cname={"old.ex.com": "gone.herokuapp.com"}, nx={"gone.herokuapp.com"}, wildcard=["9.9.9.9"])
    monkeypatch.setattr(sd, "_resolver", lambda: fake)

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            return await sd.run(parse_input("ex.com"), c)
    main, tk = asyncio.run(go())
    d = main.data
    assert main.exists is True and main.category == "info"
    assert d["count"] == 3 and d["sources"] == {"crt.sh": 2, "Cert Spotter": 2}
    assert d["actifs_count"] == 2 and d["morts_count"] == 1
    assert "dev.ex.com → 9.9.9.9 [wildcard]" in d["actifs"] and d["wildcard"] == ["9.9.9.9"]
    assert d["sensibles"] == ["dev.ex.com [dev] actif", "old.ex.com [old] mort"]
    assert any("HackerTarget" in e for e in d["sources_en_echec"])
    assert tk.platform.startswith("Subdomain takeover") and "old.ex.com → gone.herokuapp.com (Heroku)" in tk.data["candidats"][0]


def test_run_all_sources_down_is_unknown(monkeypatch):
    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda req: httpx.Response(429))) as c:
            return await sd.run(parse_input("ex.com"), c)
    r = asyncio.run(go())[0]
    assert r.exists is None and "quota" in r.error


@pytest.mark.live
def test_live_python_org():
    async def go():
        async with httpx.AsyncClient() as c:
            return await sd.run(parse_input("python.org"), c)
    r = asyncio.run(go())[0]
    assert r.data["count"] > 20 and any(a.startswith("www.python.org") for a in r.data["actifs"])

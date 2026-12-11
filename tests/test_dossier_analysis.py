"""Chronologie et liens du dossier, avec résultats fictifs et sans réseau."""
from tests.test_evidence_js import run_node


def analyse(code):
    return run_node("""
context.URLSearchParams = URLSearchParams;
vm.runInContext(fs.readFileSync("app/static/js/dossier-analysis.js", "utf8"), context);
""" + code)


def test_dossier_dates_keep_precision_and_ignore_undated_values():
    result = analyse(r"""
const answer = run(`
const target = {type: "domain", value: "atelier.invalid"};
const entry = (module, data, extra = {}) => ({
  href: "#"+module, query: target, result: { module, platform: module, exists: true, category: "info", data, ...extra },
});
reviews.set("fixture", { note: "Note fictive", updated_at: 1709251200 });
const events = dossierTimeline([
  entry("github", { _key: "fixture", created_at: "2020-02-29T23:59:59-05:00", naissance: "1980-01-01" },
    { category: "account", collected_at: "2025-02-01T12:00:00Z" }),
  entry("bluesky", { created: "2019-12", handle_history: [{ handle: "alias.invalid", since: "2020" }] },
    { category: "account" }),
  entry("mastodon", { created: "2024-01-01", created_exact: "2024-01-01T18:35:12Z" }, {category: "account"}),
  entry("crtsh", { recent_certs: ["2024-02-29 → 2024-05-01 · atelier.invalid · CA", " →  · Sans date"] }),
  entry("rdap", { creation: "2016", modification: "2025-02-30", expiration: "2030-05" }),
  entry("wayback", { first_seen: "31/03/2018", captures: ["https://web.archive.org/web/20210405150000/https://atelier.invalid/"] }),
  entry("xposedornot", { breaches: ["Forum (2022)", "Inconnu (date ?)", "Forum (2021)"] }),
  entry("xposedornot", { breach_only: true, breach_year: 2022 }, { category: "account", platform: "Forum" }),
  entry("searxng_dorks", { date_publication: "2025-03", extrait: "2024-04-04",
    requête: "2024-02-01", guessed: "2024-01-01" }),
  entry("inconnu", { date: "2013", created: "2025-01-01", naissance: "2001-01-01" }),
], { text: "Sans horodatage" }, [{ history_id: 8, query: target, started_at: 1709251200 }]);
events.map(({date, precision, type, href}) => [date, precision, type, href])
`);
console.log(JSON.stringify(answer));
""")
    by_type = {}
    for date, precision, kind, href in result:
        by_type.setdefault(kind, []).append((date, precision))
        assert href
    assert by_type == {
        "collection": [("2025-02-01", "jour"), ("2024-03-01", "jour")],
        "account": [("2020-02-29", "jour"), ("2019-12", "mois"), ("2020", "année"), ("2024-01-01", "jour")],
        "certificate": [("2024-02-29", "jour"), ("2024-05-01", "jour")],
        "breach": [("2021", "année"), ("2022", "année")],
        "registry": [("2016", "année"), ("2030-05", "mois")],
        "archive": [("2021-04-05", "jour"), ("2018-03-31", "jour")],
        "publication": [("2025-03", "mois")],
        "note": [("2024-03-01", "jour")],
    }


def test_timeline_filters_csv_and_optional_report():
    result = analyse(r"""
console.log(JSON.stringify(run(`
const a = { type: "username", value: "=alias_fictif" };
const b = { type: "domain", value: "atelier.invalid" };
const make = (date, query, source, type) => ({
  ...dossierDate(date), query, source, type, label: 'Événement "fictif"', confidence: "Info",
  url: "https://atelier.invalid/profil",
});
const events = [make("2020-03", a, "git", "account"), make("2024", a, "git", "account"),
  make("2025", b, "git", "account"), make("2026", a, "git", "note"), make("2027", a, "autre", "account")];
const filters = { target: dossierTargetKey(a), source: "git", type: "account" };
const selection = filterDossierTimeline(events, { ...filters, order: "asc" });
const markdown = reportMarkdown(reportContent({ meta: {}, rows: [], timeline: selection }));
const html = reportHtml(reportContent({ meta: {}, rows: [], timeline: selection }), new Map());
const noTimeline = reportContent({ meta: {}, rows: [] }).sections.map((s) => s.title);
({ selection, descending: filterDossierTimeline(events, filters).map((e) => e.date),
   csv: dossierTimelineCsv(selection), markdown, html, noTimeline,
   maskedAvatar: redactExport({data: {_avatar_sha256: "1".repeat(64)}}),
   invalid: ["2025-00", "2024-04-31", "0000", "2024-01-01 autre", "2024-05-01T29:20:00Z", 2024].map(dossierDate) })
`)));
""")
    assert [row["date"] for row in result["selection"]] == ["2020-03", "2024"]
    assert result["descending"] == ["2024", "2020-03"]
    assert result["invalid"] == [None] * 6
    assert '"2020-03","mois","Événement ""fictif""","\'=alias_fictif"' in result["csv"]
    assert "2024" in result["markdown"] and "mois" in result["markdown"]
    assert "2020-03" in result["html"] and "Chronologie" in result["html"]
    assert "2020-03-01" not in result["html"]
    assert "Chronologie" not in result["noTimeline"]
    assert result["maskedAvatar"] == {"data": {}}


def test_graph_shared_signals_link_saved_and_history_entries():
    result = analyse(r"""
console.log(JSON.stringify(run(`
const profile = "https://profils.invalid/alias";
const avatar = "https://cdn.invalid/fictif.webp";
const hash = "1".repeat(32);
const digest = "2".repeat(64);
const make = (_id, data, extra = {}) => ({
  module: "test", platform: _id, category: "account", exists: true, data: { _id, ...data }, ...extra,
});
const a = {type: "email", value: "fictif@atelier.invalid"};
const b = {type: "username", value: "alias"};
const c = {type: "domain", value: "atelier.invalid"};
const saved = make("saved", { username: "Alias", gravatar_hash: hash, avatar, _avatar_sha256: digest, links: [profile] },
  { pivots: [{type: "username", value: "alias"}] });
const entries = dossierResultEntries([{query: a, result: saved, history_id: 7}], [
  {history_id: 7, query: a, results: [saved, make("false", {username: "mensonge"}, {exists: false})]},
  {history_id: 9, query: b, results: [make("linked", {avatar, gravatar_hash: hash, _avatar_sha256: digest},
    {url: profile, pivots: [{type: "email", value: a.value}]}),
    make("bad", {username: "mensonge"}, {exists: false})]},
  {history_id: 10, query: c, results: [make("domain", {domain: "atelier.invalid"})]},
]);
dossierGraph(entries).map(({kind, value, targets}) => ({kind, value, urls: [...targets.values()].flatMap((t) => [...t.keys()])}))
`)));
""")
    assert {row["kind"] for row in result} == {
        "Adresse e-mail", "Avatar", "Avatar identique (SHA-256)", "Domaine", "Empreinte Gravatar", "Profil lié", "Pseudo",
    }
    assert all(len(set(row["urls"])) == 2 for row in result)
    assert all("#dossier-element-1" in row["urls"] for row in result)
    assert next(row for row in result if row["kind"] == "Profil lié")["urls"][1] == "/#ouvrir=9&fiche=card-linked"

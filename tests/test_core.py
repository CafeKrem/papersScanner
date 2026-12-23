import random
import re
import sqlite3
from pathlib import Path

import numpy as np
import pytest

from papers_scanner import analyze, collect, config, export, meaning, profile, queries, report, rankings, scholar, store, terms, venues


def make(**kw):
    base = dict(name="demo", title="Demo", queries=["handover"], min_release=19, require=[["cho", "cell"]],
                concepts={"cho": {"weight": 3, "terms": ["conditional handover", "CHO"]}, "cell": {"terms": ["5G", "NR"]}},
                release_features={"multi-hop": ["multi-hop relay"]}, synonyms={"CHO": "conditional handover"},
                min_clusters=2, max_clusters=4)
    return profile.from_dict(base | kw)


@pytest.fixture
def home(tmp_path, monkeypatch):
    for k, v in {"PROFILE_DIR": "profiles", "DATA_DIR": "data", "REPORT_DIR": "reports"}.items():
        monkeypatch.setattr(config, k, tmp_path / v)
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "data" / "papers.db")
    return tmp_path


def paper(i, title, abstract="", refs=(), **kw):
    return dict(id=i, source="openalex", title=title, abstract=abstract, year=2025, date="2025-02-01", type="article",
                venue="V", doi=f"10.1/{i}", url="https://example.org", pdf_url=None, is_oa=0, cited_by_count=1,
                authors=["Ada Lovelace"], institutions=[], keywords=[], topic=None, language="en", retracted=0,
                references=list(refs)) | kw


def test_terms_match_variants_but_not_lookalikes():
    assert profile.compile_term("conditional handover").search("Conditional-Handovers")
    assert profile.compile_term("L1/L2 triggered mobility").search("L1/L2-Triggered Mobility")
    assert not profile.compile_term("CHO").search("echo and cho cells")
    assert not profile.compile_term("cs:ProSe").search("literary prose")


def test_assess_needs_all_required_concepts():
    p = make()
    assert profile.assess(p, "Conditional handover in 5G", "")["on_topic"]
    assert not profile.assess(p, "CHO cell culture yields", "Chinese hamster ovary")["on_topic"]


@pytest.mark.parametrize("text,expected", [
    ("3GPP Release 19", {19}), ("Rel-18 and Rel-19", {18, 19}), ("Releases 17 and 18", {17, 18}),
    ("from release-20 on", {20}), ("release 2024", set()), ("R19 features", {19}), ("no release", set())])
def test_releases(text, expected):
    assert profile.releases_mentioned(text) == expected


def test_release_tiers():
    p = make()
    assert profile.release_tier(p, [18, 19], [], False) == "explicit"
    assert profile.release_tier(p, [18], [], True) == "fulltext"
    assert profile.release_tier(p, [], ["multi-hop"], False) == "feature"
    assert profile.release_tier(p, [17], [], False) == "older"
    assert profile.release_tier(p, [], [], False) == "era"


@pytest.mark.parametrize("bad", [{"name": "../x"}, {"queries": ["a, b"]}, {"require": [["nope"]]}, {"from_date": "2024"},
                                 {"typo": 1}, {"concepts": {}}])
def test_invalid_profiles_are_rejected(bad):
    with pytest.raises(profile.ProfileError):
        make(**bad)


def test_tokens_merge_acronyms_and_skip_foreign_sentences():
    count = terms.analyzer({"CHO": "conditional handover"})
    grams = count("Conditional handover (CHO) helps. CHOs fail. Die Arbeit und der Kanal werden von uns untersucht.")
    assert grams.count("conditional_handover") == 2
    assert not {"arbeit", "kanal", "und"} & set(grams)


def test_versions_merge_only_with_shared_authors():
    a = paper("W1", "A study of conditional handover", "x", ["R1"])
    b = paper("W2", "A Study of Conditional Handover.", type="preprint")
    c = paper("W3", "A study of conditional handover", authors=["Grace Hopper"])
    assert collect.find_versions([a, b]) == {"W2": "W1"}
    assert collect.find_versions([a, c]) == {}


def test_title_key_ignores_dashes_and_accents():
    assert collect.title_key("Converged RAN–CN: 5G−Advanced") == collect.title_key("converged RAN-CN, 5G-Advanced")
    assert collect.title_key("Gürsu") == "gursu" and collect.title_key("电子 与") == "电子 与"


def test_scholar_parser():
    hit = scholar.parse_result({
        "title": "[PDF] Conditional handover in NR", "result_id": "abc", "link": "https://x.org", "snippet": "We study…",
        "publication_info": {"summary": "A Lovelace, G Hopper - IEEE Access, 2025 - ieeexplore.ieee.org"},
        "inline_links": {"cited_by": {"total": 7, "cites_id": "99"}},
        "resources": [{"file_format": "PDF", "link": "https://x.org/a.pdf"}]})
    assert (hit["id"], hit["title"], hit["year"], hit["venue"]) == ("GS:abc", "Conditional handover in NR", 2025, "IEEE Access")
    assert hit["authors"] == ["A Lovelace", "G Hopper"] and hit["scholar_cited_by"] == 7 and hit["pdf_url"]
    assert scholar.parse_result({"title": "[CITATION] Old", "result_id": "z", "type": "Citation"}) is None


def seed(home):
    """Two clear groups of papers, plus one shared older reference."""
    rng = random.Random(0)
    groups = {"A": "satellite orbit beam constellation ephemeris doppler", "B": "relay routing mesh discovery hop forwarding"}
    papers = []
    for g, words in groups.items():
        for n in range(12):
            body = " ".join(rng.choices(words.split(), k=40))
            papers.append(paper(f"{g}{n}", f"Conditional handover {g} {n} {words.split()[n % 6]}", f"5G {body}.",
                                [f"{g}ref{k}" for k in range(4)] + ["OLD"] + ([f"{g}{n - 1}"] if n else [])))
    papers.append(paper("OLD", "The <script>alert(1)</script> origin", year=2018, date="2018-01-01"))
    papers[5] |= {"source": "scholar", "year": None, "date": None, "abstract": papers[5]["abstract"][:80]}
    p = make()
    profile.save(p)
    with store.connect() as db:
        store.upsert_papers(db, papers)
        store.replace_membership(db, "demo", [dict(
            id=x["id"], role="background" if x["id"] == "OLD" else "core", relevance=50, matched={}, releases=[], features=[],
            tier="background" if x["id"] == "OLD" else "era", found_by={"search"}) for x in papers])
        store.log_run(db, "demo", "collect", {})
    return p


def test_pipeline_end_to_end(home):
    p = seed(home)
    q = analyze.analyze(p)
    assert q["stability"] > 0.8
    with store.connect() as db:
        cluster = {m["id"]: m["cluster"] for m in store.members(db, "demo")}
    assert not {cluster[f"A{n}"] for n in range(12)} & {cluster[f"B{n}"] for n in range(12)}

    assert queries.foundations("demo")[0]["cited_by_core"] == 24
    assert queries.citation_path("demo", "A0", "A3")["connected"]
    assert queries.related("demo", "A3", 1)[0]["id"].startswith("A")
    assert queries.search("demo", 'relay" OR (')["total"] == 0  # user text never becomes FTS syntax
    assert queries.search("demo", "relay")["total"] > 0

    assert queries.overview("demo")["publication_kinds"] == {"unknown": 24}
    with store.connect() as db:
        db.execute("UPDATE papers SET venue='IEEE Access', venue_kind='journal' WHERE id IN ('A1','B1')")
    assert queries.search("demo", venue="access")["total"] == 2
    with store.connect() as db:
        db.execute("UPDATE papers SET venue_rank='Q1' WHERE id='A1'")
    assert [queries.search("demo", venue_rank=r)["total"] for r in ("top", "Q1", "Q2")] == [1, 1, 0]
    assert queries.overview("demo")["venue_ranks"]["papers"] == {"Q1": 1, "not ranked": 1}
    assert queries.search("demo", venue_kind="journal", cluster=cluster["A1"])["total"] == 1

    queries.rename_cluster("demo", cluster["A0"], "Satellites")
    queries.set_curation("demo", "B0", "excluded", "off topic")
    with store.connect() as db:  # a refresh rewrites the membership rows
        store.replace_membership(db, "demo", store.members(db, "demo", include_excluded=True))
    analyze.analyze(p)
    labels = {c["label"] for c in queries.overview("demo")["clusters"]}
    assert "Satellites" in labels
    assert queries.overview("demo")["core_papers"] == 23

    html = report.build("demo").read_text()
    assert "<script>alert(1)" not in html
    assert '"method":{' in html and '"trials":[' in html
    for fmt in export.FORMATS:
        assert export.export("demo", fmt).stat().st_size > 100


def test_second_clustering_leaves_the_first_one_alone(home, monkeypatch):
    p = seed(home)
    analyze.analyze(p)
    calls = []

    def fake(texts):  # no model download in the tests: satellite texts point one way, relay texts the other
        calls.append(len(texts))
        rng = np.random.default_rng(len(texts))
        base = np.array([[1.0] * 8 + [0.0] * 8 if "relay" not in t.lower() else [0.0] * 8 + [1.0] * 8 for t in texts])
        return base + rng.normal(0, 0.05, base.shape)

    monkeypatch.setattr(meaning, "_encode", fake)
    first = lambda: [tuple(r) for t in ("membership", "clusters") for r in db.execute(f"SELECT * FROM {t}")]  # noqa: E731
    with store.connect() as db:
        before = first()
    assert '"other":null' in report.build("demo").read_text()
    q = meaning.analyze_meaning(p)
    assert 0 <= q["moved"] < 24 and len(q["pairs"]) >= 2
    queries.rename_cluster("demo", 0, "By meaning", "minilm")
    meaning.analyze_meaning(p)
    assert calls == [24]  # the vectors are saved, and the name is kept
    with store.connect() as db:
        assert first() == before
    html = report.build("demo").read_text()
    assert '"other":{' in html and "By meaning" in html
    analyze.analyze(p)  # the second clustering is now out of date, so it must not be shown
    assert '"other":null' in report.build("demo").read_text()

    def offline(texts):
        raise OSError("no network")
    monkeypatch.setattr(meaning, "_encode", offline)
    with store.connect() as db:
        db.execute("DELETE FROM embeddings")
    assert meaning.analyze_meaning(p) is None


def test_clusters_without_a_real_counterpart_stay_unmatched():
    # rows: first clustering, columns: second one. Row 2 goes mostly to column 0, and column 1 comes mostly from row 0
    table = [[18, 10], [0, 0], [6, 2]]
    first, second = zip(*[(a, b) for a, row in enumerate(table) for b, n in enumerate(row) for _ in range(n)])
    assert meaning.pair_up(first, second) == {0: 0}
    assert meaning.pair_up([0, 0, 1, 1], [1, 1, 0, 0]) == {0: 1, 1: 0}


def test_long_texts_are_read_in_pieces():
    words = lambda t: len(t.split())  # noqa: E731
    text = "One two three. Four five. Six seven eight nine. Ten."
    got = meaning.pieces(text, words, 5)
    assert got == ["One two three. Four five.", "Six seven eight nine. Ten."]
    assert meaning.pieces("", words, 5) == [""]


@pytest.mark.parametrize("raw,name", [
    ("2025 IEEE 36th International Symposium on Radio (PIMRC)", "IEEE International Symposium on Radio (PIMRC)"),
    ("2012 International Conference on Computing (ICNC)", "International Conference on Computing (ICNC)"),
    ("arXiv preprint arXiv", "arXiv"), ("Available at SSRN", "SSRN"), ("IEEE Access", "IEEE Access"), (None, None), ("", None)])
def test_venue_names_lose_their_edition(raw, name):
    assert venues.clean(raw) == name


@pytest.mark.parametrize("work,source,name,expected", [
    ("article", "journal", "IEEE Access", "journal"), ("conference-paper", "book series", "Lecture Notes", "conference"),
    ("article", "repository", "Zenodo", "preprint"), ("dissertation", "repository", "DiVA", "thesis"),
    ("standard", None, "SAE Standards", "report"), (None, None, "IEEE Transactions on Mobile Computing", "journal"),
    (None, None, None, "unknown")])
def test_kind_of_publication(work, source, name, expected):
    assert venues.kind(work, source, name) == expected


# invented venues and ranks, in the two formats the sites export
SCIMAGO = ("Rank;Sourceid;Title;Type;Issn;SJR;SJR Best Quartile;Categories\n"
           '1;10;"Journal of Radio";journal;"12345678, 1234567X";2,052;Q1;"Computer Networks (Q1); Physics (Q2)"\n'
           '2;11;"International Journal of Radio";journal;"87654321";0,1;Q4;"Physics (Q4)"\n'
           '3;12;"Radio Conference";conference and proceedings;"11112222";0,3;-;"Physics"\n')
CORE = ("1,IEEE International Conference on Radio Waves,ICRW,ICORE2026,A*,Yes,4606,,\n"
        "2,Mobile Systems Conference,MOSYS,ICORE2026,B,Yes,4606,,\n"
        "3,International Conference on Cooking,ICC,ICORE2026,A,Yes,4606,,\n"
        "4,Regional Networks Meeting,RNM,ICORE2026,National: Australia,No,4606,,\n")


def test_ranks_are_matched_without_guessing(home):
    config.DATA_DIR.mkdir(parents=True)
    (config.DATA_DIR / "scimagojr 2025.csv").write_text(SCIMAGO, encoding="utf-8")
    (config.DATA_DIR / "CORE.csv").write_text(CORE, encoding="utf-8")
    cases = {  # kind, venue, issn -> rank
        "by issn": ("journal", "J. Radio", "1234-567X", "Q1"), "by title": ("journal", "Journal of Radio", None, "Q1"),
        "other journal": ("journal", "International Journal of Radio", None, "Q4"),
        "unknown journal": ("journal", "European Journal of Radio", None, None),
        "conference by title": ("conference", "International Conference on Radio Waves", None, "A*"),
        "conference by acronym alone": ("conference", "Mosys", None, "B"),
        "title and acronym": ("conference", "IEEE Conference on Mobile Systems (MOSYS)", None, "B"),
        "same acronym, other conference": ("conference", "IEEE International Conference on Communications (ICC)", None, None),
        "its workshops": ("conference", "International Conference on Radio Waves Workshops (ICRW)", None, None),
        "unranked entry": ("conference", "Regional Networks Meeting", None, None),
        "preprint": ("preprint", "Journal of Radio", None, None)}
    with store.connect() as db:
        store.upsert_papers(db, [paper(n, n, venue=v, venue_kind=k, issn=i) for n, (k, v, i, _) in cases.items()])
        assert rankings.load(db, config.DATA_DIR / "scimagojr 2025.csv")["edition"] == "Scimago 2025"
        assert rankings.load(db, config.DATA_DIR / "CORE.csv")["entries"] == 3
        assert rankings.editions(db) == {"journal": "Scimago 2025", "conference": "ICORE2026"}
        got = dict(db.execute("SELECT id, venue_rank FROM papers").fetchall())
        assert got == {n: c[3] for n, c in cases.items()}
        (config.DATA_DIR / "other.csv").write_text("a,b\n1,2\n")
        with pytest.raises(ValueError, match="neither"):
            rankings.load(db, config.DATA_DIR / "other.csv")
        assert len(rankings.editions(db)) == 2


@pytest.mark.parametrize("work,kind,name,expected", [
    ("article", "journal", "IEEE Access", "Journal article"), ("review", "journal", "IEEE Access", "Review article"),
    ("article", "journal", "IEEE Communications Magazine", "Magazine article"),
    ("article", "journal", "IEEE Communications Letters", "Letter"), (None, None, None, "Not identified"),
    ("conference-paper", "conference", "Globecom", "Conference paper"), ("dissertation", "thesis", "HAL", "Thesis")])
def test_paper_type(work, kind, name, expected):
    assert venues.paper_type(work, kind, name) == expected


def test_older_databases_get_the_new_columns(home):
    config.DATA_DIR.mkdir(parents=True)
    db = sqlite3.connect(config.DB_PATH)
    old = store.SCHEMA.replace(",\n  venue_kind TEXT, publisher TEXT, issn TEXT, venue_rank TEXT, venue_fields TEXT);", ");")
    assert old != store.SCHEMA
    db.executescript(old)
    db.execute("INSERT INTO papers(id,title) VALUES('W1','Kept')")
    db.commit()
    db.close()
    with store.connect() as db:
        r = db.execute("SELECT title, venue_kind, publisher, issn, venue_rank FROM papers").fetchone()
    assert tuple(r) == ("Kept", None, None, None, None)


def test_keys_are_redacted(monkeypatch):
    monkeypatch.setenv("OPENALEX_API_KEY", "SECRET123")
    assert "SECRET123" not in config.redact("bad url ?api_key=SECRET123 or SECRET123")


def test_scholar_searches_are_cached_and_capped(home, monkeypatch):
    sent = []

    class Fake:
        def __init__(self, params): self.params = params
        def get_account(self): return {"total_searches_left": 2}
        def get_dict(self):
            sent.append(self.params["q"])
            return {"organic_results": [{"title": "T", "result_id": "r", "publication_info": {"summary": "A - 2025 - x"}}]}

    monkeypatch.setenv("SERPAPI_API_KEY", "k")
    monkeypatch.setattr(scholar, "_client", Fake)
    assert scholar.search("q1", 2024, scholar.Budget(False)) is None and not sent  # never spends by default
    live = scholar.Budget(True)
    assert live.allowed == 2
    assert scholar.search("q1", 2024, live) and scholar.search("q1", 2024, live)
    assert sent == ["q1"]  # the second call came from the cache
    assert scholar.search("q1", 2024, scholar.Budget(False))
    assert scholar.search("q2", 2024, live) and scholar.search("q3", 2024, live) is None
    assert len(sent) == 2 and scholar.quota()["sent_by_this_tool_in_31_days"] == 2
    monkeypatch.setenv("SERPAPI_MONTHLY_LIMIT", "2")
    assert scholar.Budget(True).allowed == 0


def test_code_quoted_in_docs_matches_the_source():
    root = Path(__file__).parent.parent
    flat = lambda code: "\n".join(line.strip() for line in code.strip().splitlines())  # noqa: E731
    quotes = [(page.name, *q) for page in [*(root / "docs/code").glob("*.md"), root / "docs/methods/comparison.md"]
              for q in re.findall(r'```python title="(src/[^"]+)"\n(.*?)```', page.read_text(encoding="utf-8"), re.S)]
    assert len(quotes) > 20
    for page, source, code in quotes:
        assert flat(code) in flat((root / source).read_text(encoding="utf-8")), f"{page} quotes outdated code:\n{code}"

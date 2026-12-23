"""SQLite graph store: papers are nodes, citations are directed edges (src cites dst).

An edge may point to a paper that was never collected. Those dangling targets are kept
on purpose: they are how the tool finds influential work missing from the collection.
"""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS papers(
  id TEXT PRIMARY KEY, source TEXT, title TEXT NOT NULL, abstract TEXT, year INT, date TEXT, type TEXT,
  venue TEXT, doi TEXT, url TEXT, pdf_url TEXT, is_oa INT, cited_by_count INT, authors TEXT,
  institutions TEXT, keywords TEXT, topic TEXT, language TEXT, retracted INT DEFAULT 0,
  scholar_cited_by INT, scholar_cites_id TEXT, fetched_at TEXT DEFAULT CURRENT_TIMESTAMP,
  venue_kind TEXT, publisher TEXT, issn TEXT, venue_rank TEXT, venue_fields TEXT);
-- published lists of journal and conference ranks, loaded with `papers-scanner rankings`
CREATE TABLE IF NOT EXISTS rankings(
  kind TEXT, title TEXT, acronym TEXT, issns TEXT, rank TEXT, fields TEXT, edition TEXT);
CREATE TABLE IF NOT EXISTS citations(src TEXT, dst TEXT, PRIMARY KEY(src, dst)) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS citations_dst ON citations(dst);
-- another version of the same work (preprint, extended version) -> the one that is kept
CREATE TABLE IF NOT EXISTS aliases(alias TEXT PRIMARY KEY, canonical TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS membership(
  profile TEXT, paper TEXT, role TEXT, relevance REAL, matched TEXT, releases TEXT, features TEXT,
  tier TEXT, found_by TEXT, cluster INT, pagerank REAL, local_cites INT, reading_score REAL, x REAL, y REAL,
  PRIMARY KEY(profile, paper));
-- curation survives re-collection, so it lives apart from membership
CREATE TABLE IF NOT EXISTS curation(
  profile TEXT, paper TEXT, status TEXT, note TEXT, updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY(profile, paper));
CREATE TABLE IF NOT EXISTS clusters(
  profile TEXT, cluster INT, label TEXT, custom INT DEFAULT 0, terms TEXT, size INT, PRIMARY KEY(profile, cluster));
-- a second clustering, made with another method, beside the one in membership and clusters
CREATE TABLE IF NOT EXISTS other_membership(
  profile TEXT, method TEXT, paper TEXT, cluster INT, x REAL, y REAL, PRIMARY KEY(profile, method, paper));
CREATE TABLE IF NOT EXISTS other_clusters(
  profile TEXT, method TEXT, cluster INT, label TEXT, custom INT DEFAULT 0, terms TEXT, size INT,
  PRIMARY KEY(profile, method, cluster));
CREATE TABLE IF NOT EXISTS embeddings(digest TEXT PRIMARY KEY, vector BLOB);
CREATE TABLE IF NOT EXISTS runs(
  id INTEGER PRIMARY KEY, profile TEXT, kind TEXT, at TEXT DEFAULT CURRENT_TIMESTAMP, stats TEXT);
-- SerpApi searches are scarce: every answer is kept, and every request sent is counted
CREATE TABLE IF NOT EXISTS scholar_cache(
  query TEXT, year_from INT, page INT, at TEXT DEFAULT CURRENT_TIMESTAMP, results TEXT,
  PRIMARY KEY(query, year_from, page));
CREATE TABLE IF NOT EXISTS scholar_usage(id INTEGER PRIMARY KEY, at TEXT DEFAULT CURRENT_TIMESTAMP, query TEXT);
CREATE VIRTUAL TABLE IF NOT EXISTS papers_fts USING fts5(
  id UNINDEXED, title, abstract, tokenize='porter unicode61');
"""
JSON_COLS = {"authors", "institutions", "keywords", "matched", "releases", "features", "found_by", "terms", "stats"}
PAPER_COLS = ["id", "source", "title", "abstract", "year", "date", "type", "venue", "doi", "url", "pdf_url",
              "is_oa", "cited_by_count", "authors", "institutions", "keywords", "topic", "language",
              "retracted", "scholar_cited_by", "scholar_cites_id", "venue_kind", "publisher", "issn"]


def row(r: sqlite3.Row) -> dict:
    d = dict(r)
    for k in JSON_COLS & d.keys():
        d[k] = json.loads(d[k]) if d[k] else []
    return d


@contextmanager
def connect():
    """Open the database; commit on success, roll back on error."""
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(config.DB_PATH, timeout=30)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode=WAL")
    db.executescript(SCHEMA)
    have = {r["name"] for r in db.execute("PRAGMA table_info(papers)")}
    for column in {"venue_kind", "publisher", "issn", "venue_rank", "venue_fields"} - have:  # databases made before these columns existed
        db.execute(f"ALTER TABLE papers ADD COLUMN {column} TEXT")
    try:
        yield db
        db.commit()
    except BaseException:
        db.rollback()
        raise
    finally:
        db.close()


def upsert_papers(db, papers: list[dict]) -> None:
    sets = ",".join(f"{c}=excluded.{c}" for c in PAPER_COLS[1:] if not c.startswith("scholar_"))
    sets += ",scholar_cited_by=COALESCE(excluded.scholar_cited_by,scholar_cited_by)"
    sets += ",scholar_cites_id=COALESCE(excluded.scholar_cites_id,scholar_cites_id),fetched_at=CURRENT_TIMESTAMP"
    for p in papers:
        vals = [json.dumps(p[c], ensure_ascii=False) if c in JSON_COLS else p.get(c) for c in PAPER_COLS]
        db.execute(f"INSERT INTO papers({','.join(PAPER_COLS)}) VALUES({','.join('?' * len(PAPER_COLS))}) "
                   f"ON CONFLICT(id) DO UPDATE SET {sets}", vals)
        db.execute("DELETE FROM papers_fts WHERE id=?", (p["id"],))
        db.execute("INSERT INTO papers_fts(id,title,abstract) VALUES(?,?,?)",
                   (p["id"], p["title"], p.get("abstract") or ""))
        if p.get("references"):
            db.execute("DELETE FROM citations WHERE src=?", (p["id"],))
            db.executemany("INSERT OR IGNORE INTO citations VALUES(?,?)",
                           [(p["id"], r) for r in p["references"] if r != p["id"]])


def replace_membership(db, profile: str, rows: list[dict]) -> None:
    # keep the last cluster of each paper: the next analysis uses it to carry over hand-given names
    old = dict(db.execute("SELECT paper, cluster FROM membership WHERE profile=?", (profile,)).fetchall())
    db.execute("DELETE FROM membership WHERE profile=?", (profile,))
    db.executemany(
        "INSERT INTO membership(profile,paper,role,relevance,matched,releases,features,tier,found_by,cluster) "
        "VALUES(?,?,?,?,?,?,?,?,?,?)",
        [(profile, r["id"], r["role"], r["relevance"], json.dumps(r["matched"]), json.dumps(r["releases"]),
          json.dumps(r["features"]), r["tier"], json.dumps(sorted(r["found_by"])), old.get(r["id"])) for r in rows])


def members(db, profile: str, include_excluded: bool = False) -> list[dict]:
    q = ("SELECT p.*, m.role, m.relevance, m.matched, m.releases, m.features, m.tier, m.found_by, m.cluster, "
         "m.pagerank, m.local_cites, m.reading_score, m.x, m.y, c.status, c.note "
         "FROM membership m JOIN papers p ON p.id=m.paper "
         "LEFT JOIN curation c ON c.profile=m.profile AND c.paper=m.paper WHERE m.profile=?")
    if not include_excluded:
        q += " AND COALESCE(c.status,'')<>'excluded'"
    return [row(r) for r in db.execute(q + " ORDER BY m.reading_score DESC, p.id", (profile,))]


def edges(db, ids: set[str]) -> list[tuple[str, str]]:
    """Citations among `ids`, with alternate versions resolved to the kept paper."""
    alias = dict(db.execute("SELECT alias, canonical FROM aliases").fetchall())
    out = set()
    for s, d in db.execute("SELECT src, dst FROM citations"):
        s, d = alias.get(s, s), alias.get(d, d)
        if s != d and s in ids and d in ids:
            out.add((s, d))
    return sorted(out)


def references(db, ids: set[str]) -> dict[str, set[str]]:
    """Every reference of each paper in `ids`, including papers outside the collection."""
    alias = dict(db.execute("SELECT alias, canonical FROM aliases").fetchall())
    out: dict[str, set[str]] = {i: set() for i in ids}
    for s, d in db.execute("SELECT src, dst FROM citations"):
        s = alias.get(s, s)
        if s in out and alias.get(d, d) != s:
            out[s].add(alias.get(d, d))
    return out


def log_run(db, profile: str, kind: str, stats: dict) -> None:
    db.execute("INSERT INTO runs(profile,kind,stats) VALUES(?,?,?)", (profile, kind, json.dumps(stats)))


def last_run(db, profile: str, kind: str) -> dict | None:
    r = db.execute("SELECT * FROM runs WHERE profile=? AND kind=? ORDER BY id DESC LIMIT 1", (profile, kind)).fetchone()
    return row(r) if r else None

"""Command line: papers-scanner <command>."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import export as exporting
from . import profile as profiles
from . import queries, rankings, report, scholar, store
from .openalex import OpenAlexError
from .scholar import ScholarError

TEMPLATE = """\
name: {name}
title: {title}
description: ''
from_date: '2024-01-01'
# OpenAlex boolean queries on title + abstract (AND, OR, NOT, "phrases"; no commas)
queries:
  - '"first phrase" OR "second phrase"'
# What counts as on-topic. Terms tolerate hyphens and plurals; ALL-CAPS terms are case-sensitive.
concepts:
  main_topic:
    weight: 3
    terms: ['first phrase', 'second phrase']
  context:
    weight: 1
    terms: [5G, 6G, 3GPP]
# A paper is kept if it matches every concept of at least one line
require:
  - [main_topic, context]
exclude: []
min_relevance: 10
# Optional: min_release: 19, release_fulltext_queries, release_features, scholar_queries, synonyms, topic_words
"""


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="papers-scanner", description="Collect, cluster and explore research papers.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list", help="list profiles")
    c = sub.add_parser("new", help="create a profile to edit")
    c.add_argument("name")
    c.add_argument("--title")
    c = sub.add_parser("run", help="collect, cluster and build the dashboard")
    c.add_argument("profiles", nargs="+", help="profile names, or 'all'")
    c.add_argument("--scholar", action="store_true",
                   help="allow SerpApi searches for Scholar queries that are not cached yet (1 search per query)")
    c.add_argument("--refresh-scholar", action="store_true", help="also repeat cached Scholar queries (spends again)")
    c.add_argument("--offline", action="store_true", help="skip collection; only re-cluster and rebuild")
    c = sub.add_parser("show", help="print a profile's overview as JSON")
    c.add_argument("profile")
    c = sub.add_parser("search", help="search collected papers")
    c.add_argument("query")
    c.add_argument("--profile")
    c.add_argument("--limit", type=int, default=15)
    c = sub.add_parser("export", help="export a profile")
    c.add_argument("profile")
    c.add_argument("format", choices=sorted(exporting.FORMATS))
    c.add_argument("--core-only", action="store_true")
    c = sub.add_parser("rankings", help="load a list of journal or conference ranks, then rebuild the dashboards")
    c.add_argument("file", nargs="?", type=Path, help="Scimago or CORE export; leave out to see the lists in use")
    sub.add_parser("quota", help="show the Google Scholar (SerpApi) searches left; free")
    sub.add_parser("mcp", help="start the MCP server (stdio)")
    a = ap.parse_args(argv)
    try:
        return _run(a) or 0
    except (LookupError, ValueError, OpenAlexError, ScholarError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1


def _run(a) -> int | None:
    if a.cmd == "mcp":
        from .mcp_server import main as serve
        serve()
    elif a.cmd == "quota":
        print(json.dumps(scholar.quota(), indent=2))
    elif a.cmd == "list":
        for n in profiles.names():
            print(f"{n:28} {profiles.load(n).title}")
    elif a.cmd == "new":
        path = profiles.path_for(a.name)
        if path.exists():
            raise ValueError(f"{path} already exists")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(TEMPLATE.format(name=a.name, title=json.dumps(a.title or a.name)), encoding="utf-8")
        print(f"edit {path}, then: papers-scanner run {a.name}")
    elif a.cmd == "run":
        from .analyze import analyze
        from .collect import collect
        from .meaning import analyze_meaning
        for n in profiles.names() if a.profiles == ["all"] else a.profiles:
            p = profiles.load(n)
            print(f"== {p.title}")
            if not a.offline:
                collect(p, a.scholar, a.refresh_scholar, print)
            analyze(p, print)
            analyze_meaning(p, print)
            print(f"dashboard: {report.build(n)}")
    elif a.cmd == "rankings":
        with store.connect() as db:
            if a.file:
                print(json.dumps(rankings.load(db, a.file)))
            print("lists in use:", rankings.editions(db) or "none")
            built = [r[0] for r in db.execute("SELECT DISTINCT profile FROM clusters")]
        for n in (set(built) & set(profiles.names())) if a.file else ():
            print(f"dashboard: {report.build(n)}")
    elif a.cmd == "show":
        print(json.dumps(queries.overview(a.profile), indent=2, ensure_ascii=False))
    elif a.cmd == "search":
        r = queries.search(a.profile, a.query, limit=a.limit)
        for p in r["papers"]:
            print(f"{p['id']:14} {p['year']}  {p['title']}")
        print(f"{r['returned']} of {r['total']}")
    elif a.cmd == "export":
        print(exporting.export(a.profile, a.format, a.core_only))

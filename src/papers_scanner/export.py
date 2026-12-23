"""Export a profile: BibTeX, CSV, JSON, or GraphML for Gephi / Cytoscape."""
from __future__ import annotations

import csv
import json
import re
from pathlib import Path

import networkx as nx

from . import config, store
from .collect import title_key
from .profile import load

FORMATS = {"bibtex": "bib", "csv": "csv", "json": "json", "graphml": "graphml"}


def _bibtex(papers: list[dict]) -> str:
    kinds = {"article": "article", "conference-paper": "inproceedings", "book-chapter": "incollection",
             "book": "book", "dissertation": "phdthesis"}
    used: set[str] = set()
    out = []
    for p in papers:
        first = title_key(p["authors"][0]).split()[-1] if p["authors"] and title_key(p["authors"][0]) else "anon"
        base = f"{first}{p['year'] or ''}{(title_key(p['title']).split() or ['x'])[0]}"
        key, n = base, 1
        while key in used:
            n += 1
            key = f"{base}{n}"
        used.add(key)
        kind = kinds.get(p["type"], "misc")
        venue = {"article": "journal", "inproceedings": "booktitle", "incollection": "booktitle"}.get(kind, "howpublished")
        fields = {"title": p["title"], "author": " and ".join(p["authors"]), "year": p["year"], venue: p["venue"],
                  "doi": p["doi"], "url": p["url"]}
        body = ",\n".join(f"  {k} = {{{re.sub(r'([&%#$_])', r'\\\1', str(v)) if k not in ('doi', 'url') else v}}}"
                          for k, v in fields.items() if v)
        out.append(f"@{kind}{{{key},\n{body}\n}}")
    return "\n\n".join(out) + "\n"


def export(name: str, fmt: str, core_only: bool = False) -> Path:
    if fmt not in FORMATS:
        raise ValueError(f"format must be one of {sorted(FORMATS)}")
    load(name)
    with store.connect() as db:
        papers = [p for p in store.members(db, name) if not core_only or p["role"] == "core"]
        edges = store.edges(db, {p["id"] for p in papers})
        labels = {r["cluster"]: r["label"] for r in db.execute("SELECT * FROM clusters WHERE profile=?", (name,))}
    config.REPORT_DIR.mkdir(parents=True, exist_ok=True)
    path = config.REPORT_DIR / f"{name}.{FORMATS[fmt]}"
    cols = ["id", "title", "year", "venue", "venue_kind", "venue_rank", "venue_fields", "publisher", "doi", "url", "role", "tier", "relevance", "reading_score", "cluster",
            "cited_by_count", "local_cites", "pagerank"]
    if fmt == "bibtex":
        path.write_text(_bibtex(papers), encoding="utf-8")
    elif fmt == "csv":
        with path.open("w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow([*cols, "cluster_label", "authors", "abstract"])
            for p in papers:
                w.writerow([*(p[c] for c in cols), labels.get(p["cluster"]), "; ".join(p["authors"]), p["abstract"]])
    elif fmt == "json":
        drop = {"x", "y", "scholar_cites_id"}
        path.write_text(json.dumps({"profile": name, "nodes": [{k: v for k, v in p.items() if k not in drop} for p in papers],
                                    "edges": [{"source": s, "target": d, "type": "cites"} for s, d in edges]},
                                   ensure_ascii=False, indent=1), encoding="utf-8")
    else:
        g = nx.DiGraph()
        for p in papers:
            g.add_node(p["id"], **{c: p[c] for c in cols[1:] if p[c] is not None},
                       label=p["title"], cluster_label=labels.get(p["cluster"], ""), authors="; ".join(p["authors"]))
        g.add_edges_from(edges)
        nx.write_graphml(g, path)
    return path

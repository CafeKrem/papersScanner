"""Build a self-contained HTML dashboard (no network access, no external scripts)."""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import numpy as np

from . import analyze, config, meaning, queries, rankings, store, terms
from .profile import TIERS
from .venues import KINDS, paper_type

TEMPLATE = Path(__file__).parent / "templates" / "dashboard.html"


def _safe_url(u: str | None) -> str | None:
    return u if u and u.lower().startswith(("http://", "https://")) else None


def _method(p, collected: dict, analysed: dict) -> dict:
    """How this collection was made, from the profile and the statistics recorded by the runs."""
    plain = lambda t: t.removeprefix("cs:").removeprefix("re:")  # noqa: E731
    scholar = collected.get("scholar")
    return {
        "queries": collected.get("queries", []),
        "citing": [v for k, v in sorted(collected.items()) if k.startswith("citing_round_")],
        "scholar": scholar if isinstance(scholar, dict) else None, "scholarQueries": p.scholar_queries,
        "concepts": [{"name": n, "weight": c.get("weight", 1), "terms": [plain(t) for t in c["terms"]]}
                     for n, c in p.concepts.items()],
        "require": p.require, "exclude": [plain(t) for t in p.exclude], "minRelevance": p.min_relevance,
        "features": {n: [plain(t) for t in ts if not t.startswith("re:")] for n, ts in p.release_features.items()},
        "minShared": p.background_min_shared, "maxBackground": p.max_background,
        "core": collected.get("core"), "background": collected.get("background"),
        "merged": collected.get("merged_versions", 0),
        "weights": analysed["weights"], "neighbours": analyze.NEIGHBOURS, "runs": analyze.RUNS,
        "vocabShare": analyze.VOCAB_SHARE, "topicWords": p.topic_words, "minClusters": p.min_clusters,
        "maxClusters": p.max_clusters, "trials": analysed["trials"], "resolution": analysed["resolution"],
        "clustered": analysed["papers"], "seconds": analysed["seconds"],
        "noAbstract": analysed["papers_without_abstract"], "noReferences": analysed["papers_without_references"],
    }


def _other(db, name: str, core: list[dict]) -> dict | None:
    """The second clustering, in the order of `core`; None if it is missing or out of date."""
    key = (name, meaning.METHOD)
    place = {r["paper"]: r for r in db.execute("SELECT * FROM other_membership WHERE profile=? AND method=?", key)}
    run = store.last_run(db, name, f"analyze-{meaning.METHOD}")
    first = store.last_run(db, name, "analyze")
    # an older one refers to clusters that have been rebuilt since
    if not run or run["id"] < first["id"] or any(p["id"] not in place for p in core):
        return None
    rows = [place[p["id"]] for p in core]
    clusters = [store.row(r) for r in db.execute(
        "SELECT * FROM other_clusters WHERE profile=? AND method=? ORDER BY cluster", key)]
    keys = ("pairs", "agreement", "stability", "first", "second", "seconds")
    return {"model": meaning.MODEL.split("/")[-1], "c": [r["cluster"] for r in rows],
            "x": [round(r["x"], 4) for r in rows], "y": [round(r["y"], 4) for r in rows],
            "clusters": [{"id": c["cluster"], "label": c["label"], "terms": c["terms"][:8]} for c in clusters],
            **{k: run["stats"][k] for k in keys}}


def build(name: str) -> Path:
    with store.connect() as db:
        p = queries.require_profile(db, name)
        papers = store.members(db, name)
        clusters = [store.row(r) for r in db.execute("SELECT * FROM clusters WHERE profile=? ORDER BY cluster", (name,))]
        run = store.last_run(db, name, "collect")
        quality = store.last_run(db, name, "analyze")
        edges = store.edges(db, {x["id"] for x in papers})
        lists = rankings.editions(db)
    if not clusters:
        raise queries.NotFound(f"{name!r} has not been clustered yet; run it first")
    papers.sort(key=lambda x: (x["role"] != "core", -(x["reading_score"] or 0), x["id"]))
    core = [x for x in papers if x["role"] == "core"]
    with store.connect() as db:
        other = _other(db, name, core)

    x, vocab = terms.count_matrix(core, p.synonyms, min_df=2, plain=True)
    df = np.asarray((x > 0).sum(axis=0)).ravel()
    keep = set(np.argsort(-df, kind="stable")[:350].tolist())
    index = {terms.pretty(v): i for i, v in enumerate(vocab)}
    keep |= {index[t] for c in clusters for t in c["terms"] if t in index}
    cols = sorted(keep)
    sub = x[:, cols].tocsr()
    words = [[[int(j), int(v)] for j, v in zip(sub[i].indices, sub[i].data)] for i in range(len(core))]

    pos = {n["id"]: i for i, n in enumerate(papers)}
    data = {
        "name": name, "title": p.title, "description": p.description, "from": p.from_date, "to": p.to_date,
        "minRelease": p.min_release, "built": date.today().isoformat(), "collected": run and run["at"][:10],
        "scholar": isinstance((run or {"stats": {}})["stats"].get("scholar"), dict),
        "quality": {k: quality["stats"][k] for k in ("silhouette", "stability")},
        "tiers": TIERS, "kinds": KINDS, "rankLists": lists, "method": _method(p, (run or {"stats": {}})["stats"], quality["stats"]),
        "clusters": [{"id": c["cluster"], "label": c["label"], "size": c["size"], "terms": c["terms"][:10]} for c in clusters],
        # raw term (words joined by _ are one unit) so the page can drop fragments of longer terms
        "terms": [str(vocab[i]) for i in cols],
        "papers": [{
            "id": n["id"], "t": n["title"], "a": n["authors"][:12], "na": len(n["authors"]), "y": n["year"], "d": n["date"],
            "v": n["venue"], "k": n["venue_kind"] or "unknown", "pb": n["publisher"],
            "pt": paper_type(n["type"], n["venue_kind"], n["venue"]), "rk": n["venue_rank"], "rf": n["venue_fields"], "u": _safe_url(n["url"]), "pdf": _safe_url(n["pdf_url"]), "abs": n["abstract"],
            "core": n["role"] == "core", "tier": n["tier"], "rel": n["releases"], "feat": n["features"],
            "c": n["cluster"], "cb": n["cited_by_count"], "lc": n["local_cites"], "s": n["reading_score"],
            "x": round(n["x"] or 0, 4), "y2": round(n["y"] or 0, 4), "note": n["note"], "pin": n["status"] == "pinned",
        } for n in papers],
        "words": words, "other": other,
        "edges": [[pos[s], pos[d]] for s, d in edges],
    }
    # "<" is escaped so no title or abstract can close the script element
    blob = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    html = TEMPLATE.read_text(encoding="utf-8").replace("/*DATA*/null", blob)
    html = html.replace("<title></title>", f"<title>{p.title.replace('&', '&amp;').replace('<', '&lt;')}</title>")
    config.REPORT_DIR.mkdir(parents=True, exist_ok=True)
    out = config.REPORT_DIR / f"{name}.html"
    out.write_text(html, encoding="utf-8")
    return out

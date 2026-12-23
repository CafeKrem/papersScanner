"""Read operations shared by the CLI, the report and the MCP server."""
from __future__ import annotations

import re
from collections import Counter

import networkx as nx
import numpy as np

from . import profile as profiles
from . import rankings, store, terms
from .profile import TIERS
from .venues import paper_type


class NotFound(LookupError):
    """Nothing matches; the message says what to try instead."""


def brief(p: dict) -> dict:
    a = p["authors"]
    out = {"id": p["id"], "title": p["title"], "year": p["year"], "venue": p["venue"],
           "venue_kind": p["venue_kind"], "paper_type": paper_type(p["type"], p["venue_kind"], p["venue"]),
           "venue_rank": p["venue_rank"], "authors": ", ".join(a[:3]) + (" et al." if len(a) > 3 else ""), "cited_by": p["cited_by_count"],
           "doi": p["doi"], "url": p["url"]}
    for k in ("role", "tier", "relevance", "cluster", "local_cites", "reading_score", "status", "note"):
        if p.get(k) is not None:
            out[k] = p[k]
    return out


def _by_year(papers: list[dict]) -> dict[str, int]:
    """Google Scholar does not always give a year."""
    return dict(sorted(Counter(str(p["year"] or "unknown") for p in papers).items()))


def require_profile(db, name: str) -> profiles.Profile:
    p = profiles.load(name)
    if not db.execute("SELECT 1 FROM membership WHERE profile=? LIMIT 1", (name,)).fetchone():
        raise NotFound(f"profile {name!r} exists but has no papers yet; run the collection first")
    return p


def resolve(db, ref: str) -> str:
    """Accept an OpenAlex id or URL, a DOI, or an exact title."""
    ref = ref.strip()
    key = ref.rsplit("/", 1)[-1] if "openalex.org" in ref else ref
    r = db.execute("SELECT canonical FROM aliases WHERE alias=?", (key,)).fetchone()
    if r:
        return r[0]
    doi = re.sub(r"^(https?://(dx\.)?doi\.org/|doi:)", "", ref, flags=re.I)
    r = db.execute("SELECT id FROM papers WHERE id=? OR lower(doi)=lower(?) OR lower(title)=lower(?)",
                   (key, doi, ref)).fetchone()
    if not r:
        raise NotFound(f"no collected paper matches {ref!r}; use search to find its id")
    r2 = db.execute("SELECT canonical FROM aliases WHERE alias=?", (r[0],)).fetchone()
    return r2[0] if r2 else r[0]


def overview(name: str) -> dict:
    with store.connect() as db:
        p = require_profile(db, name)
        m = store.members(db, name)
        core = [x for x in m if x["role"] == "core"]
        clusters = [store.row(r) for r in db.execute("SELECT * FROM clusters WHERE profile=? ORDER BY cluster", (name,))]
        lists = rankings.editions(db)
        collected, analysed = store.last_run(db, name, "collect"), store.last_run(db, name, "analyze")
    return {
        "profile": name, "title": p.title, "description": p.description,
        "window": [p.from_date, p.to_date or "today"], "min_release": p.min_release,
        "core_papers": len(core), "background_papers": len(m) - len(core),
        "by_year": _by_year(core),
        "release_evidence": {t: {"papers": n, "meaning": TIERS[t]}
                             for t, n in Counter(x["tier"] for x in core).most_common()},
        "clusters": [{"cluster": c["cluster"], "label": c["label"], "papers": c["size"], "terms": c["terms"][:8]}
                     for c in clusters],
        "top_authors": Counter(a for x in core for a in x["authors"]).most_common(10),
        "top_institutions": Counter(i for x in core for i in x["institutions"]).most_common(10),
        "publication_kinds": dict(Counter(x["venue_kind"] or "unknown" for x in core).most_common()),
        "top_venues": [{"venue": v, "kind": k, "papers": n} for (v, k), n in
                       Counter((x["venue"], x["venue_kind"]) for x in core if x["venue"]).most_common(15)],
        "venue_ranks": {"lists": lists, "papers": dict(Counter(x["venue_rank"] or "not ranked" for x in core
                                                              if x["venue_kind"] in ("journal", "conference")).most_common())},
        "top_publishers": Counter(x["publisher"] for x in core if x["publisher"]).most_common(10),
        "collected_at": collected and collected["at"],
        "google_scholar": (collected or {"stats": {}})["stats"].get("scholar", "not used"),
        "cluster_quality": analysed and {k: analysed["stats"][k] for k in ("clusters", "silhouette", "stability")},
    }


SORTS = {"reading_score": "reading_score", "relevance": "relevance", "cited_by": "cited_by_count",
         "local_cites": "local_cites", "pagerank": "pagerank", "year": "date"}


def search(name: str | None = None, query: str | None = None, cluster: int | None = None, tier: str | None = None,
           year_from: int | None = None, year_to: int | None = None, role: str | None = "core",
           author: str | None = None, sort: str = "reading_score", limit: int = 20, offset: int = 0,
           venue: str | None = None, venue_kind: str | None = None,
           venue_rank: str | None = None) -> dict:
    """Filter papers. `query` is full-text over title and abstract; words are ANDed, "quotes" make a phrase."""
    if sort not in SORTS:
        raise ValueError(f"sort must be one of {sorted(SORTS)}")
    if tier and tier not in TIERS:
        raise ValueError(f"tier must be one of {sorted(TIERS)}")
    with store.connect() as db:
        if name:
            require_profile(db, name)
            pool = store.members(db, name)
        else:
            role = None
            alias = "SELECT alias FROM aliases"
            pool = [store.row(r) for r in db.execute(f"SELECT * FROM papers WHERE id NOT IN ({alias})")]
        rank: dict[str, float] = {}
        if query:
            # quote every word so user text can never be FTS syntax
            parts = re.findall(r'"([^"]+)"|(\S+)', query)
            fts = " AND ".join('"' + (a or b).replace('"', "") + '"' for a, b in parts if (a or b).strip('"'))
            if not fts:
                raise ValueError("query is empty")
            rank = {r[0]: r[1] for r in db.execute(
                "SELECT id, bm25(papers_fts, 0, 5, 1) FROM papers_fts WHERE papers_fts MATCH ?", (fts,))}
            pool = [p for p in pool if p["id"] in rank]
    for test in (
        (cluster is not None, lambda p: p.get("cluster") == cluster),
        (tier, lambda p: p.get("tier") == tier),
        (role and role != "all", lambda p: p.get("role") == role),
        (year_from, lambda p: (p["year"] or 0) >= year_from),
        (year_to, lambda p: (p["year"] or 9999) <= year_to),
        (venue, lambda p: venue.lower() in (p["venue"] or "").lower()),
        (venue_kind, lambda p: (p["venue_kind"] or "unknown") == venue_kind),
        (venue_rank, lambda p: p["venue_rank"] in (rankings.TOP if venue_rank == "top" else (venue_rank,))),
        (author, lambda p: any(author.lower() in a.lower() for a in p["authors"])),
    ):
        if test[0]:
            pool = [p for p in pool if test[1](p)]
    if query and not name:
        pool.sort(key=lambda p: rank[p["id"]])
    else:
        pool.sort(key=lambda p: (p.get(SORTS[sort]) is not None, p.get(SORTS[sort]) or 0), reverse=True)
    page = pool[offset:offset + limit]
    return {"total": len(pool), "offset": offset, "returned": len(page),
            "next_offset": offset + len(page) if offset + len(page) < len(pool) else None,
            "papers": [brief(p) for p in page]}


def paper(ref: str, max_links: int = 25) -> dict:
    with store.connect() as db:
        pid = resolve(db, ref)
        p = store.row(db.execute("SELECT * FROM papers WHERE id=?", (pid,)).fetchone())
        every = {r[0]: store.row(r) for r in db.execute("SELECT * FROM papers")}
        pairs = store.edges(db, set(every))
        places = [store.row(r) for r in db.execute("SELECT * FROM membership WHERE paper=?", (pid,))]
        labels = {(r["profile"], r["cluster"]): r["label"] for r in db.execute("SELECT * FROM clusters")}
        notes = [dict(r) for r in db.execute("SELECT profile,status,note FROM curation WHERE paper=?", (pid,))]
        versions = [every[r[0]] for r in db.execute("SELECT alias FROM aliases WHERE canonical=?", (pid,)) if r[0] in every]
        total_refs = len(store.references(db, {pid})[pid])
    by_cites = lambda ids: sorted((brief(every[i]) for i in ids), key=lambda b: -b["cited_by"])  # noqa: E731
    cites, cited = by_cites({d for s, d in pairs if s == pid}), by_cites({s for s, d in pairs if d == pid})
    return {**brief(p), "authors": p["authors"], "institutions": p["institutions"], "type": p["type"],
            "date": p["date"], "abstract": p["abstract"],
            "abstract_is_snippet": p["source"] == "scholar", "pdf_url": p["pdf_url"], "keywords": p["keywords"],
            "other_versions": [{"id": v["id"], "venue": v["venue"], "url": v["url"]} for v in versions],
            "in_profiles": [{"profile": x["profile"], "role": x["role"], "tier": x["tier"], "relevance": x["relevance"],
                             "matched": x["matched"], "releases": x["releases"], "features": x["features"],
                             "cluster": x["cluster"], "cluster_label": labels.get((x["profile"], x["cluster"]))}
                            for x in places],
            "curation": notes, "references_total": total_refs, "references_collected": len(cites),
            "references": cites[:max_links], "cited_by_collected": len(cited), "cited_by_papers": cited[:max_links]}


def _graph(db, name: str):
    require_profile(db, name)
    m = {p["id"]: p for p in store.members(db, name)}
    g = nx.DiGraph()
    g.add_nodes_from(m)
    g.add_edges_from(store.edges(db, set(m)))
    return g, m


def related(name: str, ref: str, limit: int = 15) -> list[dict]:
    """Papers close to `ref` by text, shared references and direct citation, with the reason."""
    from .analyze import WEIGHTS, text_similarity, weigh_terms

    with store.connect() as db:
        pid = resolve(db, ref)
        p = require_profile(db, name)
        core = [x for x in store.members(db, name) if x["role"] == "core"]
        ids = [x["id"] for x in core]
        if pid not in ids:
            raise NotFound(f"{pid} is not a core paper of {name!r}; related works only between core papers")
        refs = store.references(db, set(ids))
        linked = {frozenset(e) for e in store.edges(db, set(ids))}
    me = ids.index(pid)
    sims = text_similarity(weigh_terms(core, p))[me]
    out = []
    for i, other in enumerate(core):
        if i == me:
            continue
        common = len(refs[pid] & refs[ids[i]])
        coupling = common / (len(refs[pid]) * len(refs[ids[i]])) ** 0.5 if common else 0.0
        direct = frozenset((pid, ids[i])) in linked
        text = max(0.0, float(sims[i]))
        score = WEIGHTS["text"] * text + WEIGHTS["shared_references"] * coupling + WEIGHTS["direct_citation"] * direct
        out.append({**brief(other), "similarity": round(score, 3),
                    "why": {"text": round(text, 2), "shared_references": common, "direct_citation": direct}})
    return sorted(out, key=lambda o: -o["similarity"])[:limit]


def citation_path(name: str, a: str, b: str) -> dict:
    with store.connect() as db:
        g, m = _graph(db, name)
        a, b = resolve(db, a), resolve(db, b)
    for x in (a, b):
        if x not in g:
            raise NotFound(f"{x} is not in profile {name!r}")
    try:
        nodes = nx.shortest_path(g.to_undirected(as_view=True), a, b)
    except nx.NetworkXNoPath:
        return {"connected": False, "steps": []}
    return {"connected": True, "papers": [brief(m[n]) for n in nodes],
            "steps": [f"{x} cites {y}" if g.has_edge(x, y) else f"{x} is cited by {y}" for x, y in zip(nodes, nodes[1:])]}


def foundations(name: str, cluster: int | None = None, limit: int = 20) -> list[dict]:
    """Works outside the search window that the collected papers cite most."""
    with store.connect() as db:
        g, m = _graph(db, name)
    out = []
    for pid, p in m.items():
        if p["role"] == "background":
            n = sum(1 for s in g.predecessors(pid) if m[s]["role"] == "core"
                    and (cluster is None or m[s]["cluster"] == cluster))
            if n:
                out.append({**brief(p), "cited_by_core": n})
    return sorted(out, key=lambda o: -o["cited_by_core"])[:limit]


def cluster_detail(name: str, cluster: int, top: int = 10) -> dict:
    with store.connect() as db:
        p = require_profile(db, name)
        c = db.execute("SELECT * FROM clusters WHERE profile=? AND cluster=?", (name, cluster)).fetchone()
        if not c:
            ids = [r[0] for r in db.execute("SELECT cluster FROM clusters WHERE profile=?", (name,))]
            raise NotFound(f"no cluster {cluster} in {name!r}; available: {ids}")
        g, m = _graph(db, name)
    core = [x for x in m.values() if x["role"] == "core"]
    mine = [x for x in core if x["cluster"] == cluster]
    links = Counter(m[d]["cluster"] for s, d in g.edges if m[s]["cluster"] == cluster and m[s]["role"] == "core"
                    and m[d]["role"] == "core" and m[d]["cluster"] != cluster)
    return {"cluster": cluster, "label": c["label"], "named_by_hand": bool(c["custom"]), "papers": len(mine),
            "distinctive_terms": store.row(c)["terms"],
            "by_year": _by_year(mine),
            "release_evidence": dict(Counter(x["tier"] for x in mine)),
            "cites_other_clusters": {str(k): v for k, v in links.most_common()},
            "reading_list": [brief(x) for x in sorted(mine, key=lambda x: -(x["reading_score"] or 0))[:top]],
            "foundations": foundations(name, cluster, 5), "min_release": p.min_release}


def bag_of_words(name: str, cluster: int | None = None, tier: str | None = None, year: int | None = None,
                 top: int = 40) -> dict:
    """Term counts over title + abstract, plus the terms over-represented against the rest."""
    with store.connect() as db:
        p = require_profile(db, name)
        core = [x for x in store.members(db, name) if x["role"] == "core"]
    x, vocab = terms.count_matrix(core, p.synonyms, plain=True)
    mask = np.array([(cluster is None or c["cluster"] == cluster) and (tier is None or c["tier"] == tier)
                     and (year is None or c["year"] == year) for c in core])
    if not mask.any():
        raise NotFound("no papers match this filter")
    tf = np.asarray(x[mask].sum(axis=0)).ravel()
    df = np.asarray((x[mask] > 0).sum(axis=0)).ravel()
    order = np.argsort(-tf, kind="stable")[: top * 2]
    ranked = terms.drop_fragments([(vocab[i], i) for i in order if tf[i]], {vocab[i]: tf[i] for i in order})[:top]
    out = {"papers": int(mask.sum()), "terms": [{"term": terms.pretty(t), "count": int(tf[i]), "papers": int(df[i])}
                                                for t, i in ranked]}
    if not mask.all():
        out["distinctive"] = [t for t, _ in terms.distinctive(x, vocab, mask.astype(int), 20)[1]]
    return out


def trends(name: str, top: int = 15) -> dict:
    """Share of each year's papers that use a term, and which terms moved most between first and last year."""
    with store.connect() as db:
        p = require_profile(db, name)
        core = [x for x in store.members(db, name) if x["role"] == "core" and x["year"]]
    x, vocab = terms.count_matrix(core, p.synonyms, min_df=5, plain=True)
    years = np.array([c["year"] for c in core])
    sizes = Counter(years.tolist())
    usable = [y for y in sorted(sizes) if sizes[y] >= 8]
    if len(usable) < 2:
        raise NotFound("trends need at least two years with 8 or more papers")
    share = np.vstack([np.asarray((x[years == y] > 0).mean(axis=0)).ravel() for y in usable])
    change = share[-1] - share[0]
    item = lambda i: {"term": terms.pretty(vocab[i]), **{str(y): round(float(s), 3) for y, s in zip(usable, share[:, i])}}  # noqa: E731
    order = np.argsort(-change, kind="stable")
    return {"papers_per_year": {str(y): sizes[y] for y in usable}, "unit": "share of that year's papers using the term",
            "rising": [item(i) for i in order[:top]], "falling": [item(i) for i in order[::-1][:top]]}


def set_curation(name: str, ref: str, status: str | None, note: str | None) -> dict:
    """status: pinned (always kept), excluded (hidden everywhere), or none (clear)."""
    if status not in (None, "none", "pinned", "excluded"):
        raise ValueError("status must be pinned, excluded or none")
    profiles.load(name)
    with store.connect() as db:
        pid = resolve(db, ref)
        old = db.execute("SELECT * FROM curation WHERE profile=? AND paper=?", (name, pid)).fetchone()
        new_status = (old["status"] if old else None) if status is None else (None if status == "none" else status)
        new_note = (old["note"] if old else None) if note is None else (note or None)
        db.execute("INSERT OR REPLACE INTO curation(profile,paper,status,note) VALUES(?,?,?,?)",
                   (name, pid, new_status, new_note))
    return {"paper": pid, "status": new_status or "none", "note": new_note}


def rename_cluster(name: str, cluster: int, label: str, clustering: str = "main") -> dict:
    label = " ".join(label.split())
    if not 2 <= len(label) <= 80:
        raise ValueError("label must be 2 to 80 characters")
    with store.connect() as db:
        if clustering == "main":
            n = db.execute("UPDATE clusters SET label=?, custom=1 WHERE profile=? AND cluster=?", (label, name, cluster)).rowcount
        else:
            n = db.execute("UPDATE other_clusters SET label=?, custom=1 WHERE profile=? AND method=? AND cluster=?",
                           (label, name, clustering, cluster)).rowcount
        if not n:
            raise NotFound(f"no cluster {cluster} in {name!r}")
    return {"cluster": cluster, "label": label}

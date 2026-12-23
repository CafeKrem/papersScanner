"""Cluster the papers and rank them. Seconds of CPU, no GPU, no model download.

Text similarity (TF-IDF cosine) is fused with two citation signals (shared references and direct
citations) into one sparse nearest-neighbour graph. Louvain partitions it many times, each time on a random part
of the vocabulary, and the clusters kept are the ones those runs agree on. Papers with
no reference list still cluster on their text, and papers with no abstract on their references.
"""
from __future__ import annotations

import math
import re
import time
from collections import Counter

import networkx as nx
import numpy as np
from scipy import sparse
from sklearn.decomposition import TruncatedSVD
from sklearn.feature_extraction.text import TfidfTransformer
from sklearn.metrics import adjusted_rand_score, silhouette_score
from sklearn.preprocessing import normalize
from threadpoolctl import threadpool_limits

from . import store, terms
from .profile import Profile

WEIGHTS = {"text": 0.45, "shared_references": 0.35, "direct_citation": 0.2}
NEIGHBOURS = 20
LSA_DIM = 20       # only for measuring separation and merging small clusters
RUNS = 30          # consensus runs, each on a random part of the vocabulary
VOCAB_SHARE = 0.8
RESOLUTIONS = (0.6, 0.8, 1.0, 1.2, 1.5, 1.9, 2.4)


def weigh_terms(papers, profile):
    """TF-IDF over the terms that can tell sub-topics apart."""
    x, vocab = terms.count_matrix(papers, profile.synonyms, min_df=3)
    if x.shape[1] < 3:
        x, vocab = terms.count_matrix(papers, profile.synonyms, min_df=1)
    # drop terms present in more than half the papers: they define the topic, not its sub-topics
    df = np.asarray((x > 0).mean(axis=0)).ravel()
    keep = (df <= 0.5) & terms.without(vocab, profile.topic_words)
    return TfidfTransformer(sublinear_tf=True).fit_transform(x[:, keep]).tocsc()


def embed(tfidf) -> np.ndarray:
    k = min(LSA_DIM, tfidf.shape[0] - 1, tfidf.shape[1] - 1)
    return normalize(TruncatedSVD(k, random_state=0).fit_transform(tfidf))


def citation_similarity(ids, refs, edges) -> np.ndarray:
    """Weighted sum of shared references (cosine) and direct citation, for every pair of papers."""
    n = len(ids)
    index = {p: i for i, p in enumerate(ids)}
    vocab: dict[str, int] = {}
    r, c = [], []
    for i, p in enumerate(ids):
        for ref in refs[p]:
            r.append(i)
            c.append(vocab.setdefault(ref, len(vocab)))
    b = normalize(sparse.csr_matrix((np.ones(len(r)), (r, c)), shape=(n, max(1, len(vocab)))))
    shared = (b @ b.T).toarray()
    direct = np.zeros((n, n))
    for s, d in edges:
        if s in index and d in index:
            direct[index[s], index[d]] = direct[index[d], index[s]] = 1
    return WEIGHTS["shared_references"] * shared + WEIGHTS["direct_citation"] * direct


def text_similarity(tfidf) -> np.ndarray:
    x = normalize(tfidf.tocsr())
    return (x @ x.T).toarray()


def fused_graph(tfidf, cited) -> nx.Graph:
    n = tfidf.shape[0]
    w = WEIGHTS["text"] * text_similarity(tfidf) + cited
    np.fill_diagonal(w, 0)
    g = nx.Graph()
    g.add_nodes_from(range(n))
    k = min(NEIGHBOURS, n - 1)
    for i in range(n):
        for j in np.argpartition(-w[i], k - 1)[:k]:
            if w[i, j] > 0.02:
                g.add_edge(i, int(j), weight=float(w[i, j]))
    return g


def _merge_small(labels, vectors, floor, limit):
    """Fold clusters below `floor` papers, then any excess over `limit`, into the closest cluster."""
    labels = labels.copy()
    while True:
        size = Counter(labels.tolist())
        smallest, count = min(size.items(), key=lambda kv: (kv[1], kv[0]))
        if len(size) <= 2 or (count >= floor and len(size) <= limit):
            break
        centre = vectors[labels == smallest].mean(axis=0)
        others = [g for g in size if g != smallest]
        labels[labels == smallest] = max(others, key=lambda g: float(centre @ vectors[labels == g].mean(axis=0)))
    remap = {g: i for i, (g, _) in enumerate(sorted(Counter(labels.tolist()).items(), key=lambda kv: (-kv[1], kv[0])))}
    return np.array([remap[v] for v in labels.tolist()])


def perturbed_graphs(tfidf, cited) -> list[nx.Graph]:
    rng = np.random.default_rng(0)
    m = tfidf.shape[1]
    size = max(3, round(VOCAB_SHARE * m))
    return [fused_graph(tfidf[:, np.sort(rng.choice(m, size, replace=False))], cited) for _ in range(RUNS)]


def louvain(g, resolution, seed=0) -> np.ndarray:
    labels = np.zeros(len(g), dtype=int)
    for c, nodes in enumerate(nx.community.louvain_communities(g, resolution=resolution, seed=seed)):
        labels[list(nodes)] = c
    return labels


def consensus(runs: list[np.ndarray]) -> np.ndarray:
    """Cluster papers by how often the runs put them together."""
    together = np.mean([r[:, None] == r[None] for r in runs], axis=0)
    together[together < 0.4] = 0
    np.fill_diagonal(together, 0)
    return louvain(nx.from_numpy_array(together), 1.0)


def partition(graphs, vectors, profile) -> tuple[np.ndarray, dict]:
    """Try several resolutions; keep the one that is well separated AND reproducible.

    Stability: build the clusters twice, from two halves of the runs, and compare them with the adjusted
    Rand index (1 = identical clusters, 0 = no better than chance).
    """
    n = len(vectors)
    floor = max(5, round(0.03 * n))
    trials = []
    for res in RESOLUTIONS:
        runs = [louvain(g, res, seed) for seed, g in enumerate(graphs)]
        final = lambda some: _merge_small(consensus(some), vectors, floor, profile.max_clusters)  # noqa: E731
        labels = final(runs)
        stability = float(adjusted_rand_score(final(runs[::2]), final(runs[1::2])))
        k = len(set(labels.tolist()))
        sil = float(silhouette_score(vectors, labels, metric="cosine")) if 1 < k < n else 0.0
        trials.append({"resolution": res, "clusters": k, "silhouette": round(sil, 3),
                       "stability": round(stability, 3), "labels": labels})
    allowed = [t for t in trials if profile.min_clusters <= t["clusters"] <= profile.max_clusters] or trials
    best = max(allowed, key=lambda t: t["silhouette"] + 0.2 * t["stability"])
    quality = {k: best[k] for k in ("resolution", "clusters", "silhouette", "stability")}
    quality["trials"] = [{k: t[k] for k in ("resolution", "clusters", "silhouette", "stability")} for t in trials]
    return best["labels"], quality


def make_label(ranked: list[tuple[str, float]]) -> str:
    picked: list[str] = []
    for t, _ in ranked:
        words = {terms.singular(w) for w in re.split(r"[\s/-]+", t)}
        if any(words & {terms.singular(w) for w in re.split(r"[\s/-]+", p)} for p in picked):
            continue
        picked.append(t)
        if len(picked) == 3:
            break
    return " / ".join(picked) or "misc"


def layout(g, labels) -> np.ndarray:
    """Force layout where clusters start, and mostly stay, apart."""
    k = labels.max() + 1
    centres = np.array([[math.cos(2 * math.pi * c / k), math.sin(2 * math.pi * c / k)] for c in range(k)])
    rng = np.random.default_rng(0)
    start = {i: centres[labels[i]] + rng.normal(0, 0.15, 2) for i in g}
    h = nx.Graph()
    h.add_nodes_from(g)
    for a, b, d in g.edges(data=True):
        h.add_edge(a, b, weight=d["weight"] * (1.0 if labels[a] == labels[b] else 0.15))
    pos = nx.spring_layout(h, pos=start, k=2.2 / math.sqrt(len(g)), iterations=80, weight="weight", seed=0)
    xy = np.array([pos[i] for i in range(len(g))])
    # compact each cluster around a centre pushed outwards, so regions do not overlap
    mids = np.array([np.median(xy[labels == c], axis=0) for c in range(k)])
    for _ in range(200):
        for a in range(k):
            for b in range(a + 1, k):
                delta = mids[b] - mids[a]
                dist = float(np.hypot(*delta)) or 1e-6
                need = 0.5 * (math.sqrt((labels == a).mean()) + math.sqrt((labels == b).mean())) + 0.2
                if dist < need:
                    push = delta / dist * (need - dist) / 2
                    mids[a] -= push
                    mids[b] += push
    out = np.zeros_like(xy)
    for c in range(k):
        m = labels == c
        local = xy[m] - np.median(xy[m], axis=0)
        radius = np.hypot(*local.T)
        ranks = radius.argsort().argsort()
        target = 0.46 * math.sqrt(m.mean()) * np.sqrt((ranks + 0.5) / m.sum())
        out[m] = mids[c] + local / np.maximum(radius, 1e-9)[:, None] * target[:, None]
    for _ in range(60):  # nudge overlapping nodes apart
        diff = out[:, None] - out[None]
        dist = np.hypot(diff[..., 0], diff[..., 1]) + np.eye(len(out)) * 9
        push = np.clip(0.55 / math.sqrt(len(out)) - dist, 0, None)
        out += (diff / np.maximum(dist, 1e-6)[..., None] * push[..., None]).sum(axis=1) * 0.4
    return out


def _percentile(values) -> np.ndarray:
    v = np.asarray(values, dtype=float)
    if len(v) < 2:
        return np.ones(len(v))
    return np.array([((v < x).sum() + 0.5 * ((v == x).sum() - 1)) / (len(v) - 1) for x in v])


def carry_names(named: dict[str, set[str]], ids, labels) -> dict[int, str]:
    """Keep a hand-given cluster name when the new cluster holds mostly the same papers."""
    out: dict[int, str] = {}
    for label, old in named.items():
        for new in set(labels.tolist()):
            now = {p for p, v in zip(ids, labels) if v == new}
            if len(old & now) / max(1, len(old | now)) > 0.5:
                out[new] = label
    return out


TIER_BONUS = {"explicit": 1.0, "fulltext": 0.8, "feature": 0.7, "era": 0.3, "older": 0.1}


def analyze(profile: Profile, log=lambda _: None) -> dict:
    t0 = time.perf_counter()
    with store.connect() as db:
        papers = store.members(db, profile.name)
        core = sorted((p for p in papers if p["role"] == "core"), key=lambda p: p["id"])
        if len(core) < 8:
            raise ValueError(f"{profile.name!r} has {len(core)} on-topic papers; clustering needs at least 8. "
                             "Run collect first, or broaden the profile.")
        ids = [p["id"] for p in core]
        all_ids = {p["id"] for p in papers}
        edges = store.edges(db, all_ids)
        refs = store.references(db, set(ids))

    with threadpool_limits(4):
        tfidf = weigh_terms(core, profile)
        vectors = embed(tfidf)
        cited = citation_similarity(ids, refs, edges)
        g = fused_graph(tfidf, cited)
        labels, quality = partition(perturbed_graphs(tfidf, cited), vectors, profile)
        xy = layout(g, labels)
    plain, plain_vocab = terms.count_matrix(core, profile.synonyms, min_df=3, plain=True)
    keep = terms.without(plain_vocab, profile.topic_words)
    ranked = terms.distinctive(plain[:, keep], plain_vocab[keep], labels)

    cites = nx.DiGraph()
    cites.add_nodes_from(all_ids)
    cites.add_edges_from(edges)
    pagerank = nx.pagerank(cites)
    local = dict(cites.in_degree())

    newest = max(p["year"] or 0 for p in core)
    velocity = [p["cited_by_count"] / (newest - (p["year"] or newest) + 1) for p in core]
    reading = (0.35 * _percentile([p["relevance"] for p in core])
               + 0.25 * _percentile([local[i] for i in ids])
               + 0.20 * _percentile(velocity)
               + 0.20 * np.array([TIER_BONUS.get(p["tier"], 0.3) for p in core]))

    index = {p: i for i, p in enumerate(ids)}
    citers: dict[str, list[int]] = {}
    for s, d in edges:
        if s in index:
            citers.setdefault(d, []).append(index[s])
    rows = [(int(labels[i]), pagerank[p], local[p], round(float(reading[i]) * 100, 1),
             float(xy[i, 0]), float(xy[i, 1]), profile.name, p) for i, p in enumerate(ids)]
    for p in papers:
        if p["role"] == "core":
            continue
        who = citers.get(p["id"], [])
        cluster = Counter(labels[who].tolist()).most_common(1)[0][0] if who else None
        x_, y_ = xy[who].mean(axis=0) if who else (0.0, 0.0)
        rows.append((cluster, pagerank[p["id"]], local[p["id"]], None, float(x_), float(y_), profile.name, p["id"]))

    quality |= {"papers": len(core), "citations": len(edges), "weights": WEIGHTS,
                "papers_without_abstract": sum(not p["abstract"] for p in core),
                "papers_without_references": sum(not refs[i] for i in ids),
                "seconds": round(time.perf_counter() - t0, 1)}
    with store.connect() as db:
        named = {c["label"]: {r["paper"] for r in db.execute(
                    "SELECT paper FROM membership WHERE profile=? AND cluster=? AND role='core'", (profile.name, c["cluster"]))}
                 for c in db.execute("SELECT cluster, label FROM clusters WHERE profile=? AND custom=1",
                                     (profile.name,)).fetchall()}
        kept_names = carry_names(named, ids, labels)
        db.execute("UPDATE membership SET cluster=NULL, reading_score=NULL WHERE profile=?", (profile.name,))
        db.executemany("UPDATE membership SET cluster=?, pagerank=?, local_cites=?, reading_score=?, x=?, y=? "
                       "WHERE profile=? AND paper=?", rows)
        db.execute("DELETE FROM clusters WHERE profile=?", (profile.name,))
        for c in range(labels.max() + 1):
            db.execute("INSERT INTO clusters(profile,cluster,label,custom,terms,size) VALUES(?,?,?,?,?,?)",
                       (profile.name, c, kept_names.get(c) or make_label(ranked[c]), int(c in kept_names), store.json.dumps([t for t, _ in ranked[c]]),
                        int((labels == c).sum())))
        store.log_run(db, profile.name, "analyze", quality)
    log(f"clusters: {quality['clusters']} (silhouette {quality['silhouette']}, "
        f"stability {quality['stability']}) in {quality['seconds']} s")
    return quality

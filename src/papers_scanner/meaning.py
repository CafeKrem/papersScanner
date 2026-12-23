"""A second clustering, kept beside the first one so that the two can be compared.

The only difference is the text signal: sentence embeddings (all-MiniLM-L6-v2, on CPU) replace TF-IDF.
Citations, weights, consensus and the choice of resolution are those of `analyze.py`.
"""
from __future__ import annotations

import hashlib
import os
import re
import time

import networkx as nx
import numpy as np
from scipy import sparse
from scipy.linalg import orthogonal_procrustes
from scipy.optimize import linear_sum_assignment
from sklearn.metrics import adjusted_rand_score, silhouette_score
from sklearn.preprocessing import normalize
from threadpoolctl import threadpool_limits

from . import analyze, store, terms
from .profile import Profile

MODEL = "sentence-transformers/all-MiniLM-L6-v2"
METHOD = "minilm"


def _load_model():
    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
    import torch
    from sentence_transformers import SentenceTransformer
    from transformers.utils import logging

    logging.disable_progress_bar()
    logging.set_verbosity_error()
    torch.set_num_threads(4)
    try:
        return SentenceTransformer(MODEL, device="cpu", local_files_only=True)
    except OSError:  # first use: download it once (about 90 MB)
        return SentenceTransformer(MODEL, device="cpu")


def pieces(text: str, length, limit: int) -> list[str]:
    """Split a text between sentences into pieces of at most `limit` tokens, as counted by `length`."""
    out = [""]
    for sentence in re.split(r"(?<=[.!?])\s+", text.strip()):
        longer = f"{out[-1]} {sentence}".strip()
        if out[-1] and length(longer) > limit:
            out.append(sentence)
        else:
            out[-1] = longer
    return out


def _encode(texts: list[str]) -> np.ndarray:
    """The model ignores everything after 256 tokens, so a long text is read in pieces, then averaged."""
    model = _load_model()
    length = lambda t: len(model.tokenizer.tokenize(t))  # noqa: E731
    parts = [(i, piece) for i, t in enumerate(texts) for piece in pieces(t, length, model.max_seq_length - 2)]
    vectors = model.encode([piece for _, piece in parts], normalize_embeddings=True, show_progress_bar=False)
    total = np.zeros((len(texts), vectors.shape[1]))
    for (i, piece), v in zip(parts, vectors):
        total[i] += v * length(piece)
    return normalize(total)


def embeddings(papers: list[dict]) -> np.ndarray:
    """One vector of 384 numbers per paper. Saved, so only new or changed papers are computed."""
    texts = [f"{p['title']}. {p.get('abstract') or ''}" for p in papers]
    digests = [hashlib.sha256(f"{MODEL}\n{t}".encode()).hexdigest() for t in texts]
    with store.connect() as db:
        saved = dict(db.execute("SELECT digest, vector FROM embeddings").fetchall())
    missing = {d: t for d, t in zip(digests, texts) if d not in saved}
    if missing:
        new = {d: v.astype(np.float32).tobytes() for d, v in zip(missing, _encode(list(missing.values())))}
        with store.connect() as db:
            db.executemany("INSERT OR REPLACE INTO embeddings VALUES(?,?)", new.items())
        saved |= new
    return np.vstack([np.frombuffer(saved[d], dtype=np.float32) for d in digests]).astype(float)


def centre(vectors: np.ndarray) -> np.ndarray:
    """Remove what all the papers have in common, which would make every pair look similar."""
    return normalize(vectors - vectors.mean(axis=0))


def pair_up(first, second) -> dict[int, int]:
    """Match clusters one to one so that as many papers as possible are in matching clusters.

    A pair is kept only if it is the largest overlap of at least one of its two clusters, so a cluster that
    was split up is left without a match rather than tied to an unrelated one.
    """
    table = np.zeros((max(first) + 1, max(second) + 1), dtype=int)
    np.add.at(table, (np.asarray(first), np.asarray(second)), 1)
    return {int(a): int(b) for a, b in zip(*linear_sum_assignment(-table))
            if table[a, b] and table[a, b] in (table[a].max(), table[:, b].max())}


def _links_inside(citations, labels) -> dict:
    """How well the clusters follow the citation links, a signal that both methods use with the same weight."""
    inside = sum(labels[a] == labels[b] for a, b in citations.edges)
    groups = [set(np.flatnonzero(labels == c).tolist()) for c in np.unique(labels)]
    known = citations.number_of_edges() > 0
    return {"links_inside": round(inside / citations.number_of_edges(), 3) if known else None,
            "modularity": round(nx.community.modularity(citations, groups), 3) if known else None}


def analyze_meaning(profile: Profile, log=lambda _: None) -> dict | None:
    """Cluster with the language model. Reads the first clustering, and never writes to it.

    Returns None if the model is missing and cannot be downloaded: the first clustering does not need it.
    """
    t0 = time.perf_counter()
    with store.connect() as db:
        papers = store.members(db, profile.name)
        core = sorted((p for p in papers if p["role"] == "core" and p["cluster"] is not None), key=lambda p: p["id"])
        if not core:
            raise ValueError(f"{profile.name!r} has not been clustered yet; run it first")
        ids = [p["id"] for p in core]
        edges = store.edges(db, {p["id"] for p in papers})
        refs = store.references(db, set(ids))
    first = np.array([p["cluster"] for p in core])
    try:
        vectors = centre(embeddings(core))
    except OSError:
        log(f"second clustering skipped: {MODEL} is not on this computer and could not be downloaded")
        return None
    with threadpool_limits(4):
        signal = sparse.csc_matrix(vectors)
        cited = analyze.citation_similarity(ids, refs, edges)
        labels, quality = analyze.partition(analyze.perturbed_graphs(signal, cited), vectors, profile)
        xy = analyze.layout(analyze.fused_graph(signal, cited), labels)
        words = analyze.embed(analyze.weigh_terms(core, profile))

    # turn the map so that papers land as close as possible to their place on the first map
    before = np.array([[p["x"], p["y"]] for p in core])
    turn, _ = orthogonal_procrustes(xy - xy.mean(axis=0), before - before.mean(axis=0))
    xy = (xy - xy.mean(axis=0)) @ turn

    plain, vocab = terms.count_matrix(core, profile.synonyms, min_df=3, plain=True)
    keep = terms.without(vocab, profile.topic_words)
    ranked = terms.distinctive(plain[:, keep], vocab[keep], labels)

    index = {p: i for i, p in enumerate(ids)}
    citations = nx.Graph()
    citations.add_nodes_from(range(len(ids)))
    citations.add_edges_from((index[a], index[b]) for a, b in edges if a in index and b in index)
    pairs = pair_up(first, labels)
    separation = lambda space, groups: round(float(silhouette_score(space, groups, metric="cosine")), 3)  # noqa: E731
    quality |= {
        "model": MODEL, "papers": len(core), "pairs": sorted(pairs.items()),
        "agreement": round(float(adjusted_rand_score(first, labels)), 3),
        "moved": int(sum(pairs.get(a) != b for a, b in zip(first.tolist(), labels.tolist()))),
        "first": _links_inside(citations, first) | {"by_words": separation(words, first), "by_meaning": separation(vectors, first)},
        "second": _links_inside(citations, labels) | {"by_words": separation(words, labels), "by_meaning": separation(vectors, labels)},
        "seconds": round(time.perf_counter() - t0, 1)}

    key = (profile.name, METHOD)
    with store.connect() as db:
        named = {r["label"]: {m["paper"] for m in db.execute(
                    "SELECT paper FROM other_membership WHERE profile=? AND method=? AND cluster=?", (*key, r["cluster"]))}
                 for r in db.execute("SELECT cluster, label FROM other_clusters WHERE profile=? AND method=? AND custom=1",
                                     key).fetchall()}
        kept = analyze.carry_names(named, ids, labels)
        db.execute("DELETE FROM other_membership WHERE profile=? AND method=?", key)
        db.execute("DELETE FROM other_clusters WHERE profile=? AND method=?", key)
        db.executemany("INSERT INTO other_membership VALUES(?,?,?,?,?,?)",
                       [(*key, p, int(c), float(x), float(y)) for p, c, (x, y) in zip(ids, labels, xy)])
        db.executemany("INSERT INTO other_clusters VALUES(?,?,?,?,?,?,?)",
                       [(*key, c, kept.get(c) or analyze.make_label(ranked[c]), int(c in kept),
                         store.json.dumps([t for t, _ in ranked[c]]), int((labels == c).sum()))
                        for c in range(labels.max() + 1)])
        store.log_run(db, profile.name, f"analyze-{METHOD}", quality)
    log(f"second clustering ({MODEL.split('/')[-1]}): {quality['clusters']} clusters, "
        f"{quality['moved']} of {len(core)} papers change group, in {quality['seconds']} s")
    return quality

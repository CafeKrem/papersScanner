"""Each clustering step on real data. Run: uv run python examples/cluster.py

Reads the local database only: no request is sent and nothing is written.
"""
import numpy as np

from papers_scanner import analyze, profile, store, terms

print("\n== 0. Load the papers")
# --8<-- [start:load]
cho = profile.load("cho-rel19")
with store.connect() as db:
    papers = store.members(db, "cho-rel19")
    core = sorted((p for p in papers if p["role"] == "core"), key=lambda p: p["id"])
    ids = [p["id"] for p in core]
    edges = store.edges(db, {p["id"] for p in papers})
    refs = store.references(db, set(ids))
print(len(core), "papers,", len(edges), "citations")
# --8<-- [end:load]

print("\n== 1. Turn text into terms")
# --8<-- [start:words]
words = terms.analyzer(cho.synonyms)
print(words("Conditional handover (CHO) reduces radio link failures in LEO satellites."))
# --8<-- [end:words]
# --8<-- [start:tfidf]
tfidf = analyze.weigh_terms(core, cho)
print(tfidf.shape)  # papers, terms
# --8<-- [end:tfidf]

print("\n== 2. Compare every pair")
# --8<-- [start:pair]
text = analyze.text_similarity(tfidf)
cited = analyze.citation_similarity(ids, refs, edges)  # already weighted by 0.35 and 0.20
total = 0.45 * text + cited
np.fill_diagonal(total, 0)

a, b = np.unravel_index(total.argmax(), total.shape)  # the two closest papers
print(core[a]["title"], "/", core[b]["title"])
print("references:", len(refs[ids[a]]), "and", len(refs[ids[b]]), "shared:", len(refs[ids[a]] & refs[ids[b]]))
print("words:", round(text[a, b], 2), " citations:", round(cited[a, b], 2), " total:", round(total[a, b], 2))
# --8<-- [end:pair]

print("\n== 3. Build the network")
# --8<-- [start:network]
graph = analyze.fused_graph(tfidf, cited)
print(graph.number_of_nodes(), "papers,", graph.number_of_edges(), "links")
# --8<-- [end:network]

print("\n== 4. Find groups")
# --8<-- [start:consensus]
runs = [np.array([0, 0, 0, 1, 1]),   # run 1: papers A B C together, D E together
        np.array([0, 0, 0, 1, 1]),   # run 2: the same
        np.array([0, 0, 1, 1, 1])]   # run 3: C moves to the other group
together = np.mean([r[:, None] == r[None] for r in runs], axis=0)
print(together.round(2))
print(analyze.consensus(runs))
# --8<-- [end:consensus]

print("\n== 5. Choose the level of detail")
# --8<-- [start:choose]
vectors = analyze.embed(tfidf)
labels, quality = analyze.partition(analyze.perturbed_graphs(tfidf, cited), vectors, cho)
for t in quality["trials"]:
    score = t["silhouette"] + 0.2 * t["stability"]
    print(t["resolution"], "->", t["clusters"], "clusters, score", round(score, 3))
print("kept:", quality["resolution"], "sizes:", np.bincount(labels))
# --8<-- [end:choose]

print("\n== 6. Name the clusters")
# --8<-- [start:names]
counts, vocab = terms.count_matrix(core, cho.synonyms, min_df=3, plain=True)
keep = terms.without(vocab, cho.topic_words)
ranked = terms.distinctive(counts[:, keep], vocab[keep], labels)
for cluster, best in ranked.items():
    print(cluster, analyze.make_label(best))
# --8<-- [end:names]

print("\n== 7. Score the papers")
# --8<-- [start:score]
print(analyze._percentile([0, 2, 2, 10]))  # rank of each value, from 0 to 1
for p in papers[:3]:
    print(p["reading_score"], p["tier"], "|", p["title"])
# --8<-- [end:score]

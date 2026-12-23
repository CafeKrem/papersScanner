# Clustering papers, in Python

This page follows the clustering code step by step. For the ideas without code, read
[How clusters are made](../methods/clustering.md).

Each step has two blocks. **In the project** is the real code. **Try it** is a small example, with its real output on
the Conditional Handover collection of 15 December 2026. Run all the examples with:

```bash
uv run python examples/cluster.py
```

It reads your local database, sends no request and changes nothing. The examples build on each other, so start with
this one:

```python
import numpy as np

from papers_scanner import analyze, profile, store, terms

--8<-- "examples/cluster.py:load"
```

```text
108 papers, 688 citations
```

`core` holds the papers to cluster. The citations also count those from and between the foundations, so the number is
higher than the one on the dashboard.

## 1. Turn text into numbers

### Cut the text into terms

**In the project**

```python title="src/papers_scanner/terms.py"
for tok in tokenize(sentence):
    if ignored(tok):
        prev = None
        continue
    grams.append(tok)
    if prev and prev != tok:
        grams.append(f"{prev} {tok}")
    prev = tok
```

Each useful word becomes a term, and so does each pair of neighbouring words. An ignored word such as "in" or "reduces"
resets `prev`, so a pair never joins words that were not next to each other.

**Try it**

```python
--8<-- "examples/cluster.py:words"
```

```text
['conditional_handover', 'radio_link_failure', 'low_earth_orbit', 'satellite', 'low_earth_orbit satellite']
```

"Conditional handover (CHO)" is counted once, "LEO" has become `low_earth_orbit`, and "failures" has lost its plural.
The acronyms come from `synonyms` in the profile.

### Weigh the terms

**In the project**

```python title="src/papers_scanner/analyze.py"
df = np.asarray((x > 0).mean(axis=0)).ravel()
keep = (df <= 0.5) & terms.without(vocab, profile.topic_words)
return TfidfTransformer(sublinear_tf=True).fit_transform(x[:, keep]).tocsc()
```

- `x` is a table with one row per paper and one column per term, filled with counts. The title counts twice.
- `df` is the share of papers that use each term. Terms above 50% are dropped, as are the profile's `topic_words`.
- TF-IDF lowers the weight of common terms. `sublinear_tf` uses the logarithm of the count, so a term used 10 times
  does not weigh 10 times more.

**Try it**

```python
--8<-- "examples/cluster.py:tfidf"
```

```text
(108, 697)
```

Each of the 108 papers is now described by 697 numbers.

## 2. Compare every pair of papers

**In the project**

```python title="src/papers_scanner/analyze.py"
x = normalize(tfidf.tocsr())
return (x @ x.T).toarray()
```

`normalize` gives every row the length 1. The product `x @ x.T` then holds the cosine of every pair: 0 when two papers
share no term, 1 when they use the same terms in the same proportions.

The same calculation is done on the references, then the direct citations are added:

```python title="src/papers_scanner/analyze.py"
b = normalize(sparse.csr_matrix((np.ones(len(r)), (r, c)), shape=(n, max(1, len(vocab)))))
shared = (b @ b.T).toarray()
direct = np.zeros((n, n))
for s, d in edges:
    if s in index and d in index:
        direct[index[s], index[d]] = direct[index[d], index[s]] = 1
return WEIGHTS["shared_references"] * shared + WEIGHTS["direct_citation"] * direct
```

Here `b` has one column per cited work, with a 1 where the paper cites it. `direct` is filled in both directions,
because similarity has no direction.

**Try it**

```python
--8<-- "examples/cluster.py:pair"
```

```text
Parameter Estimation-Aided Conditional Handover / The Conditional Handover Parameter Optimization for 5G Networks
references: 14 and 25 shared: 12
words: 0.76  citations: 0.22  total: 0.57
```

You can check it by hand:

| Signal | Calculation | Result |
|---|---|---|
| Shared references | 12 / √(14 × 25) = 0.64, then × 0.35 | 0.22 |
| Direct citation | neither cites the other | 0 |
| Words | 0.76 × 0.45 | 0.34 |
| **Total** | | **0.57** |

The total is higher than 0.22 + 0.34 only because of rounding.

## 3. Build the network

**In the project**

```python title="src/papers_scanner/analyze.py"
k = min(NEIGHBOURS, n - 1)
for i in range(n):
    for j in np.argpartition(-w[i], k - 1)[:k]:
        if w[i, j] > 0.02:
            g.add_edge(i, int(j), weight=float(w[i, j]))
```

For each paper `i`, `argpartition` finds the 20 highest similarities without sorting the whole row. Each becomes a
link, unless it is almost zero.

**Try it**

```python
--8<-- "examples/cluster.py:network"
```

```text
108 papers, 1413 links
```

That is fewer than 108 × 20 = 2160, because two papers that choose each other share a single link.

## 4. Find the groups

**In the project**, 30 networks are built, each without a random 20% of the terms:

```python title="src/papers_scanner/analyze.py"
rng = np.random.default_rng(0)
m = tfidf.shape[1]
size = max(3, round(VOCAB_SHARE * m))
return [fused_graph(tfidf[:, np.sort(rng.choice(m, size, replace=False))], cited) for _ in range(RUNS)]
```

Louvain groups the papers of each network. `consensus` then counts how often each pair ended up together:

```python title="src/papers_scanner/analyze.py"
together = np.mean([r[:, None] == r[None] for r in runs], axis=0)
together[together < 0.4] = 0
np.fill_diagonal(together, 0)
return louvain(nx.from_numpy_array(together), 1.0)
```

- `r[:, None] == r[None]` is a table that is true where two papers have the same group.
- `np.mean` turns the 30 tables into a share between 0 and 1.
- Pairs together in fewer than 40% of the runs are ignored.
- Louvain runs one last time on these shares, which gives the final groups.

`default_rng(0)` fixes the random choices, so the same data always gives the same clusters.

**Try it** with 5 papers and 3 runs, where the runs disagree about the third paper:

```python
--8<-- "examples/cluster.py:consensus"
```

```text
[[1.   1.   0.67 0.   0.  ]
 [1.   1.   0.67 0.   0.  ]
 [0.67 0.67 1.   0.33 0.33]
 [0.   0.   0.33 1.   1.  ]
 [0.   0.   0.33 1.   1.  ]]
[0 0 0 1 1]
```

The third paper was with the first two in 2 runs out of 3 (0.67), and with the last two in only 1 (0.33). The majority
wins, so it stays in group 0.

Clusters that are too small are then merged into the closest one by `_merge_small`.

## 5. Choose the level of detail

**In the project**

```python title="src/papers_scanner/analyze.py"
stability = float(adjusted_rand_score(final(runs[::2]), final(runs[1::2])))
k = len(set(labels.tolist()))
sil = float(silhouette_score(vectors, labels, metric="cosine")) if 1 < k < n else 0.0
```

```python title="src/papers_scanner/analyze.py"
allowed = [t for t in trials if profile.min_clusters <= t["clusters"] <= profile.max_clusters] or trials
best = max(allowed, key=lambda t: t["silhouette"] + 0.2 * t["stability"])
```

- `runs[::2]` and `runs[1::2]` are the even and odd runs: two separate halves. Building the clusters from each half
  and comparing them gives the stability.
- `silhouette_score` measures the separation.
- Levels with too few or too many clusters are put aside, unless none fits.

**Try it**

```python
--8<-- "examples/cluster.py:choose"
```

```text
0.6 -> 2 clusters, score 0.307
0.8 -> 3 clusters, score 0.333
1.0 -> 3 clusters, score 0.332
1.2 -> 5 clusters, score 0.268
1.5 -> 7 clusters, score 0.247
1.9 -> 8 clusters, score 0.22
2.4 -> 8 clusters, score 0.164
kept: 1.2 sizes: [36 31 24 11  6]
```

Two or three clusters score higher, but this profile asks for at least 4 because broader groups are less useful to
read. Among the levels allowed, 1.2 is the best.

## 6. Name the clusters

**In the project**

```python title="src/papers_scanner/terms.py"
norm = tf / np.maximum(tf.sum(axis=1, keepdims=True), 1)
idf = np.log(1 + tf.sum(axis=1).mean() / np.maximum(tf.sum(axis=0), 1))
```

```python title="src/papers_scanner/terms.py"
lift = df / np.maximum(df.mean(axis=0, keepdims=True), 1e-9)
score = norm * idf * np.sqrt(df) * lift
```

This is TF-IDF again, but each cluster is treated as one long document. A term scores high when it is:

- frequent in the cluster (`norm`)
- rare overall (`idf`)
- used by many of the cluster's papers, not just one (`df`)
- used more here than in the other clusters (`lift`)

**Try it**

```python
--8<-- "examples/cluster.py:names"
```

```text
0 satellite / low earth orbit / constellation
1 parameter / model / proactive
2 l1/l2-triggered mobility / early / release
3 base station / domain / signal
4 low earth orbit non-terrestrial network / rach-less / execution
```

These are the automatic names. The dashboard shows clearer ones written by hand, such as "CHO in LEO satellite networks"
for cluster 0.

## 7. Score the papers

**In the project**

```python title="src/papers_scanner/analyze.py"
velocity = [p["cited_by_count"] / (newest - (p["year"] or newest) + 1) for p in core]
reading = (0.35 * _percentile([p["relevance"] for p in core])
           + 0.25 * _percentile([local[i] for i in ids])
           + 0.20 * _percentile(velocity)
           + 0.20 * np.array([TIER_BONUS.get(p["tier"], 0.3) for p in core]))
```

- `velocity` is the number of citations per year, so recent papers are not penalised.
- `local` counts the citations from inside the collection.
- `_percentile` replaces each value with its rank from 0 to 1. One paper with a huge number of citations therefore
  cannot crush the others.
- `TIER_BONUS` goes from 1.0 for a paper that names the release to 0.1 for one that names only older releases.

**Try it**

```python
--8<-- "examples/cluster.py:score"
```

```text
[0.  0.5 0.5 1. ]
90.0 explicit | On L1/L2-Triggered Mobility in 3GPP Release 18 and Beyond
84.5 explicit | Evolution of Layer1/Layer2-Triggered Mobility in 5G-Advanced: From Release 18 Foundation to Release 19 Enhancements and Beyond
82.4 era | Advanced Conditional Handover in 5G and Beyond Using Q-Learning
```

## Change it yourself

The settings are at the top of `src/papers_scanner/analyze.py`:

```python title="src/papers_scanner/analyze.py"
WEIGHTS = {"text": 0.45, "shared_references": 0.35, "direct_citation": 0.2}
NEIGHBOURS = 20
```

| Change | Effect |
|---|---|
| Raise `shared_references` | Groups follow research communities more than vocabulary |
| Lower `NEIGHBOURS` | More local groups |
| Raise `RUNS` | More reliable consensus, slower |
| `min_clusters`, `max_clusters` in the profile | Broader or finer groups |

Then rebuild without any request, and compare the stability shown at the top of the dashboard:

```bash
uv run papers-scanner run cho-rel19 --offline
```

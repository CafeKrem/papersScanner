# How clusters are made

The aim is to split a narrow topic into sub-topics, on an ordinary CPU, and to say honestly how solid the split is.
The Python code is explained in [Clustering papers, in Python](../code/clustering.md).

```mermaid
flowchart LR
    text["Similar words<br/>TF-IDF"] -->|"45%"| sim["Similarity<br/>of every pair"]
    shared["Shared references"] -->|"35%"| sim
    direct["Direct citation"] -->|"20%"| sim
    sim --> knn["Network of the 20<br/>closest papers"]
    knn --> louvain["Louvain, 30 runs<br/>on random words"]
    louvain --> agree["Groups the<br/>runs agree on"]
    agree --> choose["Best of 7<br/>levels of detail"]
```

## 1. Compare papers

**Words.** Titles and abstracts become counts of words and two-word terms. Common English and academic words are
removed, and acronyms are merged with their expansion. TF-IDF then gives more weight to terms that few papers use.
Words that describe the whole topic are ignored: those in `topic_words`, and any term used by more than half of the
papers.

**Shared references.** Two papers that cite the same works probably treat the same problem.

**Direct citation.** One paper cites the other.

The three are added with the weights 45%, 35% and 20%. A paper without references is still placed by its words, and one
without an abstract by its title and references.

## 2. Build the network

Each paper is linked to its 20 closest papers. Weak links would only blur the groups.

## 3. Find groups

[Louvain](https://en.wikipedia.org/wiki/Louvain_method) finds groups of papers more linked to each other than to the
rest. A single run depends on chance and on a few words, so it is done 30 times, each time on a random 80% of the
vocabulary. Papers that keep ending up together form the final clusters. Groups under 5 papers, or under 3% of the
collection, join the closest cluster.

## 4. Choose the level of detail

Seven resolutions are tried, from coarse to fine. Among those that give between `min_clusters` and `max_clusters`, the
one with the highest separation + 0.2 × stability is kept.

| Measure | Meaning |
|---|---|
| Stability | The clusters are built twice, from two halves of the runs, and compared with the adjusted Rand index. 1 = identical, 0 = chance |
| Separation | The silhouette score, from −1 to 1. High when papers are close to their own cluster and far from the others |

## 5. Label and rank

Automatic names are the terms most typical of a cluster compared with the others. You can rename a cluster through
Claude, and the name is kept while the cluster holds mostly the same papers.

The **reading score** orders papers: relevance 35%, citations from inside the collection 25%, citations per year 20%,
release evidence 20%.

## How far to trust it

Results of the two shipped profiles on 15 December 2026:

| Profile | Papers | Clusters | Stability | Separation |
|---|---|---|---|---|
| `cho-rel19` | 108 | 5 | 0.82 | 0.10 |
| `sidelink-prose-rel19` | 341 | 7 | 0.86 | 0.15 |

The clusters are fairly reproducible but overlap: the papers of a narrow topic share most of their vocabulary. Use them
to find your way, not as strict categories, and expect papers near a border to move after a refresh.

## Why this method

- **TF-IDF for the main clusters:** it runs in seconds and its result can be explained word by word. The cost is that
  synonyms must be listed in the profile. A language model is used for a [second clustering](comparison.md).
- **Why not LSA:** reducing the word space first was no more stable when the two were compared on both profiles.
- **Why 30 runs:** with one vocabulary, removing a few words changed the clusters noticeably.
- **Cost:** about 2 seconds for 108 papers and 8 seconds for 341. Every pair is compared, so time and memory grow with
  the square of the collection.

The constants are at the top of `src/papers_scanner/analyze.py`.

# Two clusterings compared

Each dashboard holds two clusterings of the same papers, and shows what differs between them.

| | Clustering 1 | Clustering 2 |
|---|---|---|
| Text is compared by | the words the papers share (TF-IDF) | their meaning ([all-MiniLM-L6-v2](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2)) |
| Citations | 35% shared references, 20% direct | the same |
| Network, consensus, choice of detail | [described here](clustering.md) | the same |
| Used by | the whole dashboard, Claude and the exports | the comparison only |

Only the text signal changes, so any difference comes from it. Clustering 2 is stored in its own tables and never
modifies clustering 1.

## Read the comparison

Open a dashboard and select **Compare two clusterings** under the title.

- **Two maps:** blue dots are the papers that changed group. Select a cluster on one map to find its papers on the other.
- **Table of numbers:** each row is a cluster of the first clustering and shows where its papers went. Select a number
  to list those papers.
- **Papers that changed group:** the full list, with both clusters.

Clusters are first matched one to one, so that as many papers as possible are in matching clusters. A match is kept only
if it is the largest overlap of at least one of the two clusters, so some clusters have none. A paper has changed group
when it is outside the match of its first cluster. If a cluster is split in two, or merged into a bigger one,
part of its papers are therefore counted as changed.

## How the language model is used

```python title="src/papers_scanner/meaning.py"
return SentenceTransformer(MODEL, device="cpu", local_files_only=True)
```

The model turns a text into 384 numbers, so that texts with a similar meaning get similar numbers. Two additions make
it work on these collections.

**Long abstracts are read in pieces.** The model ignores everything after 256 tokens, about 170 words here. That would
cut 259 of the 449 papers, often by a quarter. The text is split between sentences and the results are averaged,
weighted by length:

```python title="src/papers_scanner/meaning.py"
for (i, piece), v in zip(parts, vectors):
    total[i] += v * length(piece)
return normalize(total)
```

**The common part is removed.** In a narrow topic every paper looks alike to the model. Subtracting the average paper
leaves what makes each one different:

```python title="src/papers_scanner/meaning.py"
return normalize(vectors - vectors.mean(axis=0))
```

## Results on 15 December 2026

| | Conditional Handover | Sidelink and ProSe |
|---|---|---|
| Papers | 108 | 341 |
| Clusters, from 1 to 2 | 5 → 4 | 7 → 7 |
| Papers that changed group | 38 | 145 |
| Agreement (1 = identical, 0 = chance) | 0.52 | 0.36 |
| Citations inside a cluster | 79% → 60% | 81% → 70% |

The main difference is the same in both topics: the language model puts papers together by **approach**. Papers that
use AI or reinforcement learning form their own cluster, whatever they apply it to. Clustering 1 follows the
**technology** studied and keeps more of the citation links together.

Clustering 2 also has weak points. In the sidelink topic it forms a small mixed group, where project records in German
sit beside a few general papers: the model was trained mostly on English.

Use clustering 1 to follow a technology and its literature, and clustering 2 to find who uses a similar approach.

## Cost

The model is downloaded once, about 90 MB, and PyTorch takes about 900 MB of disk. The vectors are saved in the
database, so a later run only computes new or changed papers. A first run takes about 7 seconds for 108 papers and 20
seconds for 341, on the CPU. Abstracts are never sent anywhere.

If the model cannot be downloaded, the run continues and the dashboard is built without the comparison.

# How papers are collected

The same description, with the real numbers of a collection, is at the bottom of each [dashboard](../dashboard.md).
The Python code is explained in [Collecting papers, in Python](../code/collection.md).

```mermaid
flowchart TD
    start(["Run a profile"]) --> search["1. Search OpenAlex<br/>titles and abstracts, then full texts"]
    search --> topic{"2. On topic?"}
    topic -->|no| dropped["Dropped"]
    topic -->|yes| citing["3. Papers that cite them<br/>same filter"]
    citing --> gs["4. Google Scholar results<br/>same filter"]
    gs --> refs{"5. Cited by 3 or more<br/>collected papers?"}
    refs -->|yes| bg["Added as a foundation"]
    refs -->|no| link["Only the citation link is kept"]
    bg --> merge["6. Merge versions<br/>of the same paper"]
    link --> merge
    merge --> save[("Save")]
```

## 1. Search

Each entry in `queries` is sent to OpenAlex, limited to the publication window. Each entry in
`release_fulltext_queries` is then searched in full texts. That second search finds papers that name a release only in
their body, but it covers only the papers whose full text OpenAlex has.

## 2. Filter

OpenAlex decides what is found, and the profile decides what is kept. The title and abstract are checked for each
concept, and a paper stays if:

- it matches every concept of at least one line in `require`
- it contains no term in `exclude`
- it is not retracted, nor a type such as a dataset or an editorial
- its relevance reaches `min_relevance`

**Relevance** adds up the concepts found. A concept counts 1.5 if it appears in the title, plus 0.5 for each mention in
the abstract, up to 3 mentions. That is multiplied by the concept's weight, and the total is put on a scale of 0 to 100.

This step matters because acronyms are ambiguous. "CHO" is conditional handover, but also a hamster cell line used in
biology.

## 3. Follow citations forward

Papers that cite the results are fetched and go through the same filter. `citation_rounds` repeats this step.

## 4. Google Scholar

Scholar results are matched to OpenAlex by title. A match brings the full record. A paper without a match is kept with
Scholar's short extract in place of an abstract, and without references. See [the quota rules](../scholar.md).

## 5. Foundations

Works cited by at least `background_min_shared` collected papers are fetched, the most cited first. One that is on
topic and inside the window joins the collection. The others become background: useful to read, but not counted as
results and not used to form clusters.

## 6. Merge versions

A preprint and its published version become one paper when their titles are the same, apart from case, accents and
punctuation, and they share an author's surname. The published version is kept.

## Release evidence

Few papers name the 3GPP release they build on. Each one is tagged with the first evidence that applies:

| Tag | Meaning |
|---|---|
| `explicit` | The title or abstract names the target release or a later one |
| `fulltext` | Found by the full-text queries |
| `feature` | Mentions a feature listed in `release_features` |
| `older` | The title or abstract names only earlier releases |
| `era` | Published in the window, no release found |

!!! warning
    `era` and `older` papers are on topic, but nothing shows that they address the target release. Filter them out when
    you need the strict set.

## Where a paper was published

The journal, conference or archive comes from OpenAlex's main record of the paper. The year and edition number are
removed from conference names, so that all editions count together. Each paper also gets one kind of publication:

| Kind | Includes |
|---|---|
| Journal or magazine | Articles and reviews |
| Conference | Conference and workshop papers |
| Preprint or repository | arXiv, TechRxiv, Zenodo and other archives |
| Thesis | Master's and doctoral theses |
| Report or standard | Project reports, SAE standards |
| Book | Books and chapters |
| Not identified | Google Scholar results without a source |

The report also separates journal articles, reviews, letters and magazine articles.

## Rank of the journal or conference

| | Ranks | List | Matched by |
|---|---|---|---|
| Journals | Q1 to Q4 | [Scimago](https://www.scimagojr.com/journalrank.php) | ISSN, then identical title |
| Conferences | A*, A, B, C | [CORE/ICORE](https://portal.core.edu.au/conf-ranks/) | Title, or acronym with a similar title |

Q1 is the top quarter of the journals of a field. A journal in several fields gets its best quartile, as Scimago
does. Journals and conferences use different scales: a Q1 journal is not "an A* journal".

A venue without a confident match has no rank. That does not mean it is bad: the list may not cover it. Workshops
do not receive the rank of their conference. Every paper gets the rank from the edition that is loaded, not from the
year it was published.

### Load or update a list

Download the file in your browser, then load it. The dashboards are rebuilt, and nothing is collected again.

=== "Conferences"

    Open [portal.core.edu.au/conf-ranks](https://portal.core.edu.au/conf-ranks/), keep the latest edition, search with
    an empty box, and select **Export**.

    ```bash
    uv run papers-scanner rankings ~/Downloads/CORE.csv
    ```

=== "Journals"

    Open [scimagojr.com/journalrank.php](https://www.scimagojr.com/journalrank.php) and select **Download data**.

    ```bash
    uv run papers-scanner rankings ~/Downloads/"scimagojr 2025.csv"
    ```

`uv run papers-scanner rankings` without a file shows the lists in use.

The place of publication and its rank do not change the relevance, the clusters or the reading score. They describe
the venue, not the paper.

## What can be missing

- Papers that use other words than the profile's queries and concepts
- Papers published outside the window that fewer than 3 collected papers cite
- 3GPP specifications and meeting documents, which the profiles do not search for and OpenAlex is not designed to cover

# Dashboard

Each profile has one page, `reports/NAME.html`. It is a single file that works offline, so you can send it to someone.

| Part | What it shows |
|---|---|
| Citation map | One dot per paper, grouped by cluster. Orange dots name the target release or study one of its features |
| Read first | The papers with the best reading score. Select one to read its abstract and follow its citations |
| Bag of words | The terms used most, or those most distinctive of the current selection |
| Terms by cluster | The share of each cluster's papers that use a term |
| Journals, conferences, publishers | Where the papers were published. Select a row to see only its papers |
| Kinds of publication | How many are journal papers, conference papers, preprints, theses and so on |
| Rank of the journal or conference | How many papers are in Q1 journals or A* and A conferences. Select a row to filter by it |
| Papers by quarter | When the papers were published |
| Papers | The full list, sortable |
| Two ways to cluster | What changes when a language model compares the papers ([details](methods/comparison.md)) |
| How this was made | The queries, rules and clustering results of this collection |

The filters at the top apply to every part except "Two ways to cluster" and "How this was made". Selecting a word filters by that word.

!!! note "Reading the map"
    Clusters are pushed apart to keep them readable. The distance between two dots does not measure how similar the
    papers are. Use `papers_related` through Claude for that.

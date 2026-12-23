# Research profiles

A profile is a YAML file in `profiles/` that says what to search for and what counts as on topic. Create one with:

```bash
uv run papers-scanner new my-topic --title "My topic"
```

You can also ask Claude: it can read an existing profile as a model and save a new one.

## A short example

```yaml
name: my-topic
title: My topic
from_date: '2024-01-01'
queries:
  - '"conditional handover" OR "conditional handoff"'
concepts:
  main:
    weight: 3
    terms: ['conditional handover', CHO]
  context:
    weight: 1
    terms: [5G, 6G, 3GPP]
require:
  - [main, context]
min_relevance: 10
```

## Fields

| Field | Meaning | Default |
|---|---|---|
| `queries` | OpenAlex searches on title and abstract. Use `AND`, `OR`, `NOT` and quotes, no commas | required |
| `concepts` | Named groups of terms, each with a weight | required |
| `require` | Combinations of concepts. A paper must match every concept of at least one line | any concept |
| `min_relevance` | Lowest accepted relevance score, 0 to 100 | 0 |
| `exclude` | Terms that reject a paper | none |
| `from_date`, `to_date` | Publication window | 2024-01-01, today |
| `min_release` | Target 3GPP release, such as 19 | none |
| `release_features` | Features that reveal work on that release | none |
| `release_fulltext_queries` | Searches on full texts, to find the release named in the body | none |
| `scholar_queries` | Google Scholar searches | none |
| `citation_rounds` | How many times to follow citing papers | 1 |
| `background_min_shared`, `max_background` | When a cited work is added as a foundation, and how many at most | 3, 150 |
| `min_clusters`, `max_clusters` | Accepted number of clusters | 4, 8 |
| `topic_words` | Words that describe the whole topic, ignored when clustering | none |
| `synonyms` | Acronyms and their expansion, counted as one term | none |

## How terms match

- Hyphens, spaces and plurals do not matter: `conditional handover` also finds "Conditional-Handovers".
- Short capitals such as `CHO` match capitals only. For other words, add `cs:` in front, as in `cs:ProSe`, so that
  ProSe is never confused with prose.
- `re:` in front makes the term a regular expression.
- `release` is a built-in concept for `require`. It means the paper names the target release or a later one.

## Tune a profile

1. Run it, then open the dashboard and look at the lowest reading scores in the table.
2. If they are off topic, raise `min_relevance`, or add a term to `exclude`.
3. If known papers are missing, add a query, or loosen `require`.

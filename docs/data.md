# Data and backup

Everything collected is in one SQLite file, `data/papers.db`. It survives a restart, and an interrupted write is rolled
back to the last complete state.

## Data model

Papers are nodes and citations are directed links. A paper can belong to several profiles, so what depends on a profile
is in `membership`.

```mermaid
erDiagram
    papers ||--o{ citations : "cites"
    papers ||--o{ aliases : "has versions"
    papers ||--o{ membership : "belongs to"
    papers ||--o{ curation : "annotated by"
    clusters |o--o{ membership : "groups"
    papers {
        text id PK
        text title
        text abstract
        int year
        text venue
        text venue_kind
        text publisher
        text issn
        text venue_rank
        text venue_fields
        text doi
        int cited_by_count
    }
    citations {
        text src PK
        text dst PK
    }
    aliases {
        text alias PK
        text canonical
    }
    membership {
        text profile PK
        text paper PK
        text role
        text tier
        real relevance
        int cluster
        real reading_score
    }
    clusters {
        text profile PK
        int cluster PK
        text label
        int custom
    }
    curation {
        text profile PK
        text paper PK
        text status
        text note
    }
```

The diagram shows the main columns; the full schema is in `store.py`. The second clustering is in `other_membership` and `other_clusters`, and its text vectors in `embeddings`. Three tables stand alone: `scholar_cache` holds
saved answers, `scholar_usage` the searches spent, and `runs` the history. `papers_fts` is the search index.

A citation may point to a paper that was never collected. Those links are kept, because they reveal influential works
that are missing.

## What a refresh keeps

| Data | After the next collection |
|---|---|
| Papers and citations | Updated and added to, never deleted |
| Profile membership and clusters | Rebuilt |
| Cluster names you gave | Kept while the cluster holds mostly the same papers |
| Pins, exclusions and notes | Kept |
| Google Scholar answers | Kept |

## Back up

The database is not in git and has no automatic backup. Copy it when no run is in progress:

```bash
cp data/papers.db ~/papers-backup.db
```

Papers can be collected again. Notes, exclusions, cluster names and Scholar answers cannot be recovered for free.

# Architecture

Nothing runs in the background. Each command opens the database, does its work and exits. The MCP server runs only
while Claude Code uses it.

## Overview

```mermaid
flowchart TD
    user(["You"])
    claude(["Claude Code"])
    subgraph computer["Your computer"]
        cli["Command line<br/>cli.py"]
        mcp["MCP server<br/>mcp_server.py"]
        core["Core<br/>collect, analyze, queries"]
        profiles["profiles/*.yaml<br/>what to search"]
        db[("data/papers.db<br/>SQLite graph")]
        reports["reports/<br/>dashboards and exports"]
    end
    subgraph web["Web APIs"]
        openalex["OpenAlex"]
        serpapi["SerpApi<br/>Google Scholar"]
    end
    user --> cli
    user --> claude
    claude <-->|"17 tools"| mcp
    cli --> core
    mcp --> core
    profiles --> core
    core <--> db
    core --> reports
    core --> openalex
    core -.->|"only when asked"| serpapi
```

## Modules

Arrows mean "uses". `config.py` (paths, keys, limits) is left out. The command line and the MCP server call the same
functions, so they give the same answers.

```mermaid
flowchart TD
    subgraph entry["Entry points"]
        cli["cli.py"]
        mcp["mcp_server.py"]
    end
    subgraph work["Pipeline"]
        collect["collect.py<br/>search, filter, follow citations"]
        analyze["analyze.py<br/>cluster and rank"]
        meaning["meaning.py<br/>second clustering"]
    end
    subgraph results["Results"]
        report["report.py<br/>dashboard"]
        queries["queries.py<br/>search, related, trends"]
        export["export.py<br/>BibTeX, CSV, JSON, GraphML"]
    end
    subgraph base["Shared"]
        openalex["openalex.py"]
        scholar["scholar.py<br/>cache and quota"]
        profile["profile.py<br/>relevance rules"]
        terms["terms.py<br/>bag of words"]
        store["store.py<br/>SQLite graph"]
    end
    entry --> work
    entry --> results
    collect --> openalex
    collect --> scholar
    collect --> profile
    collect --> store
    meaning --> analyze
    analyze --> terms
    analyze --> store
    report --> queries
    queries --> terms
    queries --> store
    export --> store
    scholar --> store
```

## A question from Claude

```mermaid
sequenceDiagram
    actor U as You
    participant C as Claude Code
    participant M as MCP server
    participant D as papers.db
    U->>C: What should I read first on LTM?
    C->>M: papers_overview
    M->>D: read
    D-->>M: clusters and release evidence
    M-->>C: JSON
    C->>M: papers_cluster
    M-->>C: reading list
    C->>M: papers_get
    M-->>C: abstracts and citations
    C-->>U: Answer with references
```

## Security

| Risk | Protection |
|---|---|
| API keys leaking | Read from `.env`, which git ignores, and removed from error messages |
| Spending the Scholar quota | Saved answers first, off by default, [hard limits](scholar.md) |
| Hostile text in a title or abstract | Escaped in the dashboard. Claude is told to treat it as data, not instructions |
| Profile name used as a file path | Only lowercase letters, digits, `-` and `_` are accepted |

## Where to make changes

| To do this | Change this |
|---|---|
| Add a topic | A new file in `profiles/`, no code |
| Add a source, such as arXiv | A module that returns the same record as `openalex.to_paper`, called from `collect.py` |
| Tune the clustering | The constants at the top of `analyze.py` |
| Add a tool for Claude | A function in `queries.py`, then a short wrapper in `mcp_server.py` |
| Change the dashboard | `templates/dashboard.html`, then `papers-scanner run all --offline` |

Run the tests with `uv run pytest`.

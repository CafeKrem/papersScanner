# Papers Scanner

Papers Scanner collects research papers on a topic into a citation graph, groups them into clusters, and lets you
explore the result in a dashboard or by asking Claude.

## Install

```bash
uv sync
cp .env.example .env    # then add your OpenAlex key
```

An OpenAlex key is free at [openalex.org/settings/api](https://openalex.org/settings/api). A SerpApi key is optional
and adds [Google Scholar](scholar.md).

## First run

```bash
uv run papers-scanner list              # the profiles you have
uv run papers-scanner run cho-rel19     # collect, cluster, build the dashboard
xdg-open reports/cho-rel19.html
```

A run takes 10 to 60 seconds, needs no GPU, and uses a few cents of the free $1 a day OpenAlex gives you.

## Commands

| Command | What it does |
|---|---|
| `list` | List the research profiles |
| `new NAME` | Create a profile to edit |
| `run NAME` or `run all` | Collect, cluster and rebuild the dashboard |
| `run NAME --offline` | Re-cluster and rebuild without collecting again |
| `run NAME --scholar` | Also spend Google Scholar searches on queries not cached yet |
| `search "WORDS" --profile NAME` | Search the collected papers |
| `show NAME` | Print a summary as JSON |
| `export NAME FORMAT` | Write `bibtex`, `csv`, `json` or `graphml` to `reports/` |
| `quota` | Show the Google Scholar searches left, for free |

Put `uv run papers-scanner` in front of each one, from the project folder.

## Where to go next

- See the results: [Open the app](open.md)
- Follow a new topic: [Research profiles](profiles.md)
- Understand what the clusters mean: [How clusters are made](methods/clustering.md)
- Follow the Python code step by step: [collecting](code/collection.md), [clustering](code/clustering.md)
- Change the code: [Architecture](architecture.md)

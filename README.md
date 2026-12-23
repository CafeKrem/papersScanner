# Papers Scanner

Collects research papers on a topic into a citation graph, groups them into clusters, and makes the result
explorable in a dashboard and from Claude through an MCP server.

```bash
uv sync
cp .env.example .env                      # add your OpenAlex key
uv run papers-scanner run cho-rel19       # collect, cluster, build reports/cho-rel19.html
```

Google Scholar searches are never spent unless you add `--scholar`.

## Documentation

The pages are in `docs/` and are built with [Zensical](https://zensical.org):

```bash
uv run --group docs zensical serve        # live preview on http://localhost:8000
uv run --group docs zensical build        # then open site/index.html, no server needed
```

| Page | Content |
|---|---|
| [Get started](docs/index.md) | Installation and commands |
| [Open the app](docs/open.md) | See the results |
| [Research profiles](docs/profiles.md) | Follow a new topic |
| [How papers are collected](docs/methods/collection.md) | Queries, filters, citations |
| [How clusters are made](docs/methods/clustering.md) | Method, quality and limits |
| [Collecting](docs/code/collection.md) and [clustering](docs/code/clustering.md) in Python | The code, step by step, with examples to run |
| [Two clusterings compared](docs/methods/comparison.md) | Words against a language model |
| [Claude (MCP)](docs/claude.md) | Connection and tools |
| [Architecture](docs/architecture.md) | Modules and data flow |
| [Data and backup](docs/data.md) | Database and what a refresh keeps |

Run the tests with `uv run pytest`.

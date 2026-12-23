# Claude (MCP)

The MCP server lets Claude search the collection, read abstracts, follow citations and start new collections.

## Connect

`.mcp.json` registers the server for this folder: start `claude` here and approve `papers-scanner`. To have it in
every project, run this once from the project folder:

```bash
claude mcp add --scope user papers-scanner -- uv run --quiet --directory "$PWD" papers-scanner mcp
```

## Things to ask

- What are the main clusters in cho-rel19, and what should I read first in each?
- Compare how the papers on RACH-less handover evaluate interruption time.
- Which handover papers are in Q1 journals?
- Which sidelink papers appeared in IEEE Transactions on Vehicular Technology?
- Which sidelink papers study multi-hop relay, and what earlier work do they rely on?
- Create a profile on AI-based beam management in 5G-Advanced, then collect it.
- Exclude this paper from the profile and note why.

## Tools

| Tool | Purpose |
|---|---|
| `papers_list_profiles` | List the profiles |
| `papers_overview` | Clusters, years, release evidence, main authors, journals, conferences and publishers |
| `papers_search` | Search and filter papers, also by journal, conference, kind of publication or rank |
| `papers_get` | Abstract, details and citation neighbours of up to 10 papers |
| `papers_cluster` | Terms, reading list and foundations of one cluster |
| `papers_related` | Closest papers to one paper, with the reason |
| `papers_citation_path` | Citation chain between two papers |
| `papers_foundations` | Earlier works the collection cites most |
| `papers_bag_of_words` | Term counts, with filters |
| `papers_trends` | Terms that rise or fall over the years |
| `papers_get_profile`, `papers_save_profile` | Read, create or replace a profile |
| `papers_collect` | Refresh a profile and its dashboard |
| `papers_scholar_quota` | Google Scholar searches left |
| `papers_curate` | Pin, exclude or annotate a paper |
| `papers_name_cluster` | Rename a cluster |
| `papers_export` | Write a file to `reports/` |

!!! warning "Claude sees abstracts, not full papers"
    The database holds titles, abstracts and citation links. Open the paper itself before relying on a detailed claim.

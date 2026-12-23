# Google Scholar quota

Google Scholar is read through SerpApi, whose plans allow a limited number of searches. The tool spends them only when
told to.

| Command | Searches used |
|---|---|
| `run NAME` | 0, saved answers only |
| `run NAME --scholar` | 1 for each query without a saved answer |
| `run NAME --refresh-scholar` | 1 for each query in the profile |
| `quota` | 0 |

Each search returns up to 20 results. Every answer is saved in the database.

```mermaid
flowchart TD
    q(["Scholar query"]) --> r{"Refresh requested?"}
    r -->|no| c{"Saved answer?"}
    c -->|yes| free["Use it, free"]
    c -->|no| b{"Live search allowed<br/>and budget left?"}
    r -->|yes| b
    b -->|yes| count["Count it, then send 1 search"]
    count --> keep[("Save the answer")]
    b -->|no| fallback["Use the saved answer if there is one,<br/>otherwise skip the query"]
```

The budget is the smallest of three numbers:

- `SERPAPI_RUN_LIMIT` in `.env`, 10 by default
- `SERPAPI_MONTHLY_LIMIT`, 250 by default, minus what was sent in the last 31 days
- what SerpApi says is left on your account

# Open the app

The app is a web page on your computer, one per research profile. There is no server to start and no account.

```bash
cd ~/Documents/papersScanner
xdg-open reports/cho-rel19.html              # Conditional Handover
xdg-open reports/sidelink-prose-rel19.html   # Sidelink and ProSe
```

You can also open the `reports` folder in your file manager and double-click a file.

![The dashboard of the Conditional Handover profile](img/dashboard.png)

## First steps in the page

1. Read the list on the right: the papers to start with are at the top.
2. Select a dot or a title to see the abstract and follow its citations.
3. Choose a cluster or type a word in the filter bar. The charts and the table follow.
4. Select **How this was made**, under the title, to see the queries and the clustering results.

The [dashboard page](dashboard.md) describes each part.

## The three ways in

| To do this | Open |
|---|---|
| Explore the papers yourself | `reports/NAME.html` |
| Ask questions in plain language | `claude` in the project folder, then approve `papers-scanner` ([details](claude.md)) |
| Read this documentation | `site/index.html` |

## Get newer papers

```bash
uv run papers-scanner run cho-rel19
```

Then reload the page in the browser. This does not use any Google Scholar search.

## If something is wrong

| Problem | Solution |
|---|---|
| The file does not exist | Run the profile: the page is created at the end of a run |
| The page shows old results | Reload it after the run has finished |
| `uv` says there is no project | Go to the project folder first with `cd` |
| A new profile is not in `reports` | Run it once with `uv run papers-scanner run NAME` |

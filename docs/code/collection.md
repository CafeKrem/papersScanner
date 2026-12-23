# Collecting papers, in Python

This page follows the collection code step by step. For the ideas without code, read
[How papers are collected](../methods/collection.md).

Each step has two blocks. **In the project** is the real code. **Try it** is a small example, with its real output.
Run all the examples with:

```bash
uv run python examples/collect.py
```

It sends 2 or 3 OpenAlex requests, spends no Google Scholar search and writes nothing to the database. The outputs
below are from 15 December 2026; yours will change as papers are published.

## 1. Search OpenAlex

**In the project**

```python title="src/papers_scanner/openalex.py"
def search(self, boolean_query: str, from_date=None, to_date=None, n_max=600, fulltext=False):
    field = "fulltext" if fulltext else "title_and_abstract"
    q = Works().search_filter(**{field: boolean_query})
    return self._run(self._window(q, from_date, to_date), n_max)
```

- `Works()` comes from pyalex and stands for all the papers in OpenAlex.
- `search_filter` keeps those whose title or abstract matches. With `fulltext=True` it looks in the full text instead.
- `_window` adds the publication dates.
- `_run` reads the result pages, 200 papers at a time, and adds up the cost.

Each result then goes through `to_paper`, which turns OpenAlex's nested answer into a simple dictionary: `id`,
`title`, `abstract`, `authors`, `references` and so on. The rest of the code uses only that dictionary.

**Try it**

```python
--8<-- "examples/collect.py:search"
```

```text
87 papers found with 1 request
W4400908455 2024 Conditional Handover for UAV-UEs | 0 references
W4407989727 2025 In-time conditional handover for B5G/6G | 18 references
W4405937557 2024 Parameter Estimation-Aided Conditional Handover | 14 references
```

The first paper has no references in OpenAlex. That happens, and it is why clustering does not rely on citations alone.

## 2. Keep what is on topic

### Match a term

**In the project**

```python title="src/papers_scanner/profile.py"
words = [re.escape(w) for w in re.split(r"[\s\-‐-―/]+", term.strip()) if w]
```

```python title="src/papers_scanner/profile.py"
body = r"[\s\-‐-―/]*".join(words) if len(words) > 1 else words[0]
return re.compile(rf"(?<!\w){body}(?:s|es)?(?!\w)", 0 if case_sensitive else re.I)
```

The term is cut into words, then joined with a pattern that accepts a space, a hyphen, a slash or nothing.
`(?:s|es)?` accepts a plural. `(?<!\w)` and `(?!\w)` stop a match in the middle of a longer word.

**Try it**

```python
--8<-- "examples/collect.py:term"
```

```text
True
False
```

### Score a paper

**In the project**

```python title="src/papers_scanner/profile.py"
for name, (weight, terms) in rules["concepts"].items():
    best += weight * 3
    hits = [t for t, rx in terms if rx.search(text)]
    if hits:
        matched[name] = [h.removeprefix("re:").removeprefix("cs:") for h in hits]
        in_title = any(rx.search(title) for _, rx in terms)
        mentions = sum(len(rx.findall(abstract)) for _, rx in terms)
        score += weight * ((1.5 if in_title else 0) + min(mentions, 3) / 2)
```

- A concept in the title is worth 1.5.
- Each mention in the abstract is worth 0.5, up to 3 mentions, so repeating a word does not help.
- Both are multiplied by the concept's weight.
- `best` is the highest possible total. Dividing by it gives a score from 0 to 100.

The paper must also satisfy one line of `require`:

```python title="src/papers_scanner/profile.py"
ok = any(set(group) <= have for group in profile.require) if profile.require else bool(matched)
```

`have` is the set of concepts found, and `set(group) <= have` means "every concept of this line was found".

**Try it**

```python
--8<-- "examples/collect.py:assess"
```

```text
True 25.9 [19] {'conditional_handover': ['conditional handover'], 'handover': ['handover'], 'cellular': ['5G', 'non-terrestrial network']}
False 0.0
```

How the first score is reached:

| Concept | Weight | Title | Abstract | Points |
|---|---|---|---|---|
| conditional handover | 3 | 1.5 | 0 | 4.5 |
| handover | 1 | 1.5 | 0 | 1.5 |
| cellular | 0.5 | 1.5 | 0.5 | 1.0 |
| **Total** | | | | **7.0** |

The seven concepts of this profile have weights that add up to 9, so the maximum is 9 × 3 = 27, and 7 / 27 = 25.9%. The
profile accepts papers from 12. The second paper is about hamster cells, which are also called CHO: no concept matches,
so it is rejected.

## 3. Follow citations forward

**In the project**

```python title="src/papers_scanner/collect.py"
frontier = [i for i in found]
for n in range(profile.citation_rounds):
    if not frontier:
        break
    before = set(found)
    new = add(client.citing(sorted(frontier), profile.from_date, profile.to_date), "citing")
    frontier = [i for i in found if i not in before]
```

`frontier` holds the papers whose citing papers have not been read yet. After a round, it holds only the papers just
added, so no paper is asked about twice. `add` applies the filter of step 2.

**Try it**

```python
--8<-- "examples/collect.py:citing"
```

```text
62 papers cite these 20, and 19 are on topic
```

Most citing papers are about something else. In the full run almost all the others were already found by the queries,
so this step added only 1 paper.

## 4. Add Google Scholar

**In the project**

```python title="src/papers_scanner/scholar.py"
hit = cached(query, year_from, page)
if hit is None or refresh:
    if not budget.take():
        return None if hit is None else _papers(hit)
    with store.connect() as db:  # counted before sending, so a crash can never hide a request
        db.execute("INSERT INTO scholar_usage(query) VALUES(?)", (query,))
```

The saved answer is read first. A search is sent only if there is none, or if you asked for a refresh, and only if
`budget.take()` agrees. The search is counted before it is sent, so the quota is never underestimated.

**Try it**

```python
--8<-- "examples/collect.py:scholar"
```

```text
20 results, 0 searches spent
```

## 5. Add the foundations

**In the project**

```python title="src/papers_scanner/collect.py"
counts = Counter(r for p in core.values() for r in set(p["references"]) if r not in found)
wanted = [i for i, c in counts.most_common(profile.max_background) if c >= profile.background_min_shared]
```

The first line counts how many collected papers cite each outside work. The second keeps the most cited ones, at most
`max_background`, and only those cited by at least `background_min_shared` papers.

**Try it**

```python
--8<-- "examples/collect.py:foundations"
```

```text
74 outside works are cited by 3 papers or more
18 Seamless Handover in LEO Based Non-Terrestrial Networks: Service Continuity and Optimization
17 Handover Solutions for 5G Low-Earth Orbit Satellite Networks
```

## 6. Merge the versions of a paper

**In the project**

```python title="src/papers_scanner/collect.py"
group.sort(key=lambda p: (p["source"] != "openalex", p["type"] == "preprint", not p.get("abstract"),
                          -len(p["references"]), -p["cited_by_count"], p["id"]))
keep = group[0]
for other in group[1:]:
    a, b = _surnames(keep), _surnames(other)
    if not a or not b or a & b:
        alias[other["id"]] = keep["id"]
```

`group` holds papers with the same simplified title. Python sorts `False` before `True`, so the first one is, in order
of priority: from OpenAlex, not a preprint, with an abstract, with the most references. The others become its aliases
if they share an author's surname `a & b`, or if the authors of one are unknown.

**Try it**

```python
--8<-- "examples/collect.py:versions"
```

```text
{'W1': 'W2'}
```

The preprint W1 now points to the article W2, although the capitals and the dash differ.

## 7. Tag the release evidence

**In the project**

```python title="src/papers_scanner/profile.py"
if any(r >= profile.min_release for r in releases):
    return "explicit"
if fulltext_hit:
    return "fulltext"
if features:
    return "feature"
return "older" if releases else "era"
```

The first rule that applies wins, from the strongest evidence to the weakest.

**Try it**

```python
--8<-- "examples/collect.py:tier"
```

```text
[19] explicit
[17] older
[] era
```

## 8. Save the graph

**In the project**

```python title="src/papers_scanner/store.py"
db.executemany("INSERT OR IGNORE INTO citations VALUES(?,?)",
               [(p["id"], r) for r in p["references"] if r != p["id"]])
```

Each paper is a row in `papers`, and each citation a row in `citations`: `src` cites `dst`. Everything is written in
one transaction, so an interrupted run leaves the previous collection intact.

**Try it**

```python
--8<-- "examples/collect.py:graph"
```

```text
18 Seamless Handover in LEO Based Non-Terrestrial Networks: Service Continuity and Optimization
17 Handover Solutions for 5G Low-Earth Orbit Satellite Networks
```

It is the same answer as in step 5, this time asked directly to the database. The tables are described in
[Data and backup](../data.md).

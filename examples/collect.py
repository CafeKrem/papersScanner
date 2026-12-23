"""Each collection step on real data. Run: uv run python examples/collect.py

Sends 2 or 3 OpenAlex requests (about $0.003 of the free daily dollar) and no Google Scholar search.
Nothing is written to the database.
"""
from collections import Counter

from papers_scanner import profile, scholar, store
from papers_scanner.collect import find_versions
from papers_scanner.openalex import Client

cho = profile.load("cho-rel19")

print("\n== 1. Search")
# --8<-- [start:search]
client = Client()
papers, total = client.search('"conditional handover"', from_date="2024-01-01")
print(total, "papers found with", client.requests, "request")
for p in papers[:3]:
    print(p["id"], p["year"], p["title"], "|", len(p["references"]), "references")
# --8<-- [end:search]

print("\n== 2. Filter")
# --8<-- [start:term]
handover = profile.compile_term("conditional handover")
print(bool(handover.search("Conditional-Handovers in 5G")))  # hyphen, capitals, plural
print(bool(profile.compile_term("CHO").search("cho cells")))  # short capitals match capitals only
# --8<-- [end:term]
# --8<-- [start:assess]
good = profile.assess(cho, "Conditional handover for 5G satellite networks",
                      "We study CHO in Release 19 non-terrestrial networks.")
bad = profile.assess(cho, "CHO cell culture for antibody production", "Chinese hamster ovary cells.")
print(good["on_topic"], good["score"], good["releases"], good["matched"])
print(bad["on_topic"], bad["score"])
# --8<-- [end:assess]

print("\n== 3. Follow citations forward")
# --8<-- [start:citing]
ids = [p["id"] for p in papers[:20]]
citing = client.citing(ids, from_date="2024-01-01")
kept = [p for p in citing if profile.assess(cho, p["title"], p["abstract"])["on_topic"]]
print(len(citing), "papers cite these 20, and", len(kept), "are on topic")
# --8<-- [end:citing]

print("\n== 4. Google Scholar")
# --8<-- [start:scholar]
budget = scholar.Budget(live=False)  # saved answers only
hits = scholar.search(cho.scholar_queries[0], 2024, budget)
print(len(hits or []), "results,", budget.sent, "searches spent")
# --8<-- [end:scholar]

print("\n== 5. Foundations")
# --8<-- [start:foundations]
with store.connect() as db:
    members = store.members(db, "cho-rel19")
    core = {p["id"] for p in members if p["role"] == "core"}
    refs = store.references(db, core)
titles = {p["id"]: p["title"] for p in members}
counts = Counter(work for cited in refs.values() for work in cited if work not in core)
print(sum(n >= 3 for n in counts.values()), "outside works are cited by 3 papers or more")
for work, n in counts.most_common(2):
    print(n, titles.get(work, "not collected"))
# --8<-- [end:foundations]

print("\n== 6. Merge versions")
# --8<-- [start:versions]
def version(id, title, type):
    return {"id": id, "title": title, "type": type, "source": "openalex", "abstract": "...",
            "authors": ["Ana Silva"], "references": [], "cited_by_count": 0}

print(find_versions([version("W1", "Fast Handover: A Study", "preprint"),
                     version("W2", "Fast handover – a study", "article")]))
# --8<-- [end:versions]

print("\n== 7. Release evidence")
# --8<-- [start:tier]
for releases in ([19], [17], []):
    print(releases, profile.release_tier(cho, releases, features=[], fulltext_hit=False))
# --8<-- [end:tier]

print("\n== 8. Read the graph")
# --8<-- [start:graph]
with store.connect() as db:
    rows = db.execute("""
        SELECT p.title, COUNT(*) AS n
        FROM citations c
        JOIN membership m ON m.paper = c.src AND m.profile = 'cho-rel19' AND m.role = 'core'
        JOIN papers p ON p.id = c.dst
        GROUP BY c.dst ORDER BY n DESC LIMIT 2""").fetchall()
for r in rows:
    print(r["n"], r["title"])
# --8<-- [end:graph]

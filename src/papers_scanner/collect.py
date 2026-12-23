"""Collect the papers of a profile: search, filter, follow citations, add foundations."""
from __future__ import annotations

import re
import unicodedata
from collections import Counter
from collections.abc import Callable

from . import rankings, scholar, store
from .openalex import Client
from .profile import Profile, assess, release_tier

Log = Callable[[str], None]


def title_key(title: str) -> str:
    """Compare titles whatever their accents, case, dashes and punctuation (any script)."""
    t = "".join(c for c in unicodedata.normalize("NFKD", title or "") if not unicodedata.combining(c)).lower()
    return re.sub(r"[\W_]+", " ", t).strip()


def _surnames(p: dict) -> set[str]:
    return {title_key(a).split()[-1] for a in p["authors"] if title_key(a)}


def find_versions(papers: list[dict]) -> dict[str, str]:
    """Map duplicate versions (preprint vs published) to the version that is kept."""
    groups: dict[str, list[dict]] = {}
    for p in papers:
        key = title_key(p["title"])
        if len(key.split()) >= 3:
            groups.setdefault(key, []).append(p)
    alias = {}
    for group in groups.values():
        group.sort(key=lambda p: (p["source"] != "openalex", p["type"] == "preprint", not p.get("abstract"),
                                  -len(p["references"]), -p["cited_by_count"], p["id"]))
        keep = group[0]
        for other in group[1:]:
            a, b = _surnames(keep), _surnames(other)
            if not a or not b or a & b:
                alias[other["id"]] = keep["id"]
    return alias


def collect(profile: Profile, live_scholar: bool = False, refresh_scholar: bool = False, log: Log = lambda _: None) -> dict:
    client = Client()
    found: dict[str, dict] = {}          # every paper seen
    found_by: dict[str, set[str]] = {}   # provenance
    fulltext_hits: set[str] = set()
    verdict: dict[str, dict] = {}
    stats: dict = {"queries": []}

    def judge(p: dict) -> bool:
        if p["id"] not in verdict:
            verdict[p["id"]] = assess(profile, p["title"], p["abstract"])
        return bool(verdict[p["id"]]["on_topic"] and p["title"] and not p["retracted"]
                    and p["type"] not in profile.exclude_types)

    def add(papers: list[dict], origin: str) -> int:
        new = 0
        for p in papers:
            if judge(p):
                if p["id"] not in found:
                    found[p["id"]] = p
                    new += 1
                found_by.setdefault(p["id"], set()).add(origin)
        return new

    with store.connect() as db:
        pinned = [r["paper"] for r in db.execute(
            "SELECT paper FROM curation WHERE profile=? AND status='pinned'", (profile.name,))]

    for q in profile.queries:
        papers, total = client.search(q, profile.from_date, profile.to_date, profile.max_per_query)
        new = add(papers, "search")
        stats["queries"].append({"query": q, "hits": total, "read": len(papers), "new_on_topic": new})
        log(f"search: {total} hits, {new} new on-topic  <- {q[:90]}")
    for q in profile.release_fulltext_queries:
        papers, total = client.search(q, profile.from_date, profile.to_date, profile.max_per_query, fulltext=True)
        fulltext_hits |= {p["id"] for p in papers}
        new = add(papers, "fulltext")
        stats["queries"].append({"query": q, "fulltext": True, "hits": total, "read": len(papers), "new_on_topic": new})
        log(f"full text: {total} hits, {new} new on-topic  <- {q[:90]}")

    # forward snowballing: on-topic papers that cite what we already have
    frontier = [i for i in found]
    for n in range(profile.citation_rounds):
        if not frontier:
            break
        before = set(found)
        new = add(client.citing(sorted(frontier), profile.from_date, profile.to_date), "citing")
        frontier = [i for i in found if i not in before]
        stats[f"citing_round_{n + 1}"] = new
        log(f"citing papers, round {n + 1}: {new} new on-topic")

    if profile.scholar_queries:
        budget = scholar.Budget(live_scholar or refresh_scholar)
        stats["scholar"] = _add_scholar(profile, client, found, found_by, add, budget, refresh_scholar, log)

    missing_pins = [i for i in pinned if i not in found and not i.startswith("GS:")]
    for p in client.by_ids(missing_pins) if missing_pins else []:
        found[p["id"]] = p
        judge(p)
        found_by.setdefault(p["id"], set()).add("pinned")

    # backward snowballing: works that several collected papers cite
    alias = find_versions(list(found.values()))
    core = {i: p for i, p in found.items() if i not in alias}
    counts = Counter(r for p in core.values() for r in set(p["references"]) if r not in found)
    wanted = [i for i, c in counts.most_common(profile.max_background) if c >= profile.background_min_shared]
    background = {}
    for p in client.by_ids(wanted):
        if not p["title"]:
            continue
        in_window = (p["date"] or "") >= profile.from_date and (not profile.to_date or p["date"] <= profile.to_date)
        if judge(p) and in_window:
            core[p["id"]] = p
            found_by.setdefault(p["id"], set()).add("referenced")
        else:
            verdict.setdefault(p["id"], assess(profile, p["title"], p["abstract"]))
            background[p["id"]] = p
            found_by.setdefault(p["id"], set()).add("referenced")
    everything = {**background, **{i: found[i] for i in alias}, **core}
    alias = find_versions(list(everything.values()))
    log(f"foundations: {len(background)} works cited by at least {profile.background_min_shared} collected papers")

    rows = []
    for pid, p in everything.items():
        if pid in alias:
            continue
        v = verdict[pid]
        versions = {pid} | {a for a, c in alias.items() if c == pid}
        is_core = bool(versions & (core.keys() | found.keys()))
        hit = bool(versions & fulltext_hits)
        rows.append({
            "id": pid, "role": "core" if is_core else "background", "relevance": v["score"],
            "matched": v["matched"], "releases": v["releases"], "features": v["features"],
            "tier": release_tier(profile, v["releases"], v["features"], hit) if is_core else "background",
            "found_by": set().union(*(found_by.get(i, set()) for i in versions)),
        })
    with store.connect() as db:
        store.upsert_papers(db, list(everything.values()))
        rankings.apply(db)
        db.executemany("DELETE FROM aliases WHERE alias=?", [(c,) for c in set(alias.values())])
        db.executemany("INSERT OR REPLACE INTO aliases VALUES(?,?)", alias.items())
        store.replace_membership(db, profile.name, rows)
        stats |= {"core": sum(r["role"] == "core" for r in rows),
                  "background": sum(r["role"] == "background" for r in rows),
                  "merged_versions": len(alias), "openalex_requests": client.requests,
                  "openalex_cost_usd": round(client.cost_usd, 4)}
        store.log_run(db, profile.name, "collect", stats)
    log(f"stored {stats['core']} core + {stats['background']} background papers "
        f"({stats['merged_versions']} duplicate versions merged, {client.requests} requests, "
        f"${client.cost_usd:.3f} of the daily OpenAlex allowance)")
    return stats


def _add_scholar(profile, client, found, found_by, add, budget, refresh, log) -> dict:
    """Match Scholar hits to OpenAlex by title; keep the unmatched ones as Scholar-only nodes."""
    s = {"results": 0, "already_known": 0, "matched_in_openalex": 0, "scholar_only": 0,
         "queries_without_data": 0, "searches_spent": 0}
    by_title = {title_key(p["title"]): p for p in found.values()}
    for q in profile.scholar_queries:
        hits = scholar.search(q, int(profile.from_date[:4]), budget, refresh)
        if hits is None:
            s["queries_without_data"] += 1
            continue
        for hit in hits:
            s["results"] += 1
            key = title_key(hit["title"])
            known = by_title.get(key)
            if known is None:
                match = next((p for p in client.by_title(hit["title"]) if title_key(p["title"]) == key), None)
                if match and (match["date"] or "") >= profile.from_date and add([match], "scholar"):
                    known = by_title[key] = found[match["id"]]
                    s["matched_in_openalex"] += 1
                elif match is None and add([hit], "scholar"):
                    by_title[key] = hit
                    s["scholar_only"] += 1
            else:
                s["already_known"] += 1
            if known is not None:
                found_by.setdefault(known["id"], set()).add("scholar")
                known["scholar_cited_by"] = hit["scholar_cited_by"]
                known["scholar_cites_id"] = hit["scholar_cites_id"]
    s["searches_spent"] = budget.sent
    log(f"Google Scholar: {s}")
    return s

"""Google Scholar through SerpApi (google-search-results). Optional: needs SERPAPI_API_KEY."""
from __future__ import annotations

import contextlib
import json
import re
import sys

from . import config, store, venues


class ScholarError(RuntimeError):
    pass


def available() -> bool:
    return config.serpapi_key() is not None


def parse_result(r: dict) -> dict | None:
    """One SerpApi organic result -> a paper record (abstract holds Scholar's snippet only)."""
    title = re.sub(r"^\s*(\[[A-Z]+\]\s*)+", "", r.get("title") or "").strip()
    if not title or not r.get("result_id") or r.get("type", "").lower() == "citation":
        return None
    info = r.get("publication_info") or {}
    summary = info.get("summary") or ""
    parts = [p.strip() for p in summary.split(" - ")]
    years = re.findall(r"\b(?:19|20)\d{2}\b", summary)
    authors = [a["name"] for a in info.get("authors") or [] if a.get("name")]
    if not authors and parts:
        authors = [a.strip() for a in parts[0].replace("…", "").split(",") if a.strip()]
    venue = re.sub(r",?\s*(?:19|20)\d{2}$", "", parts[1]).strip(" …") if len(parts) > 2 else None
    cited = (r.get("inline_links") or {}).get("cited_by") or {}
    pdf = next((x.get("link") for x in r.get("resources") or [] if x.get("file_format") == "PDF"), None)
    return {
        "id": f"GS:{r['result_id']}", "source": "scholar", "title": title,
        "abstract": r.get("snippet"), "year": int(years[-1]) if years else None, "date": None,
        "type": "scholar-result", "venue": venues.clean(venue),
        "venue_kind": venues.kind(None, None, f"{venue or ''} {r.get('link') or ''}"), "publisher": None, "doi": None, "url": r.get("link"), "pdf_url": pdf,
        "is_oa": int(bool(pdf)), "cited_by_count": cited.get("total") or 0, "authors": authors,
        "institutions": [], "keywords": [], "topic": None, "language": None, "retracted": 0,
        "references": [], "scholar_cited_by": cited.get("total") or 0, "scholar_cites_id": cited.get("cites_id"),
    }


def _client(params: dict):
    from serpapi import GoogleScholarSearch

    client = GoogleScholarSearch({**params, "api_key": config.serpapi_key()})
    client.timeout = 60  # the library default is 60000 seconds
    return client


def _call(fn) -> dict:
    try:
        with contextlib.redirect_stdout(sys.stderr):  # the library prints; stdout belongs to MCP
            return fn()
    except Exception as e:
        raise ScholarError(f"SerpApi request failed: {config.redact(e)}") from None


def quota() -> dict:
    """Searches left. Asks SerpApi's account endpoint, which is free, and applies the local limit too."""
    if not available():
        raise ScholarError("SERPAPI_API_KEY is not set; add it to .env to enable Google Scholar")
    account = _call(lambda: _client({}).get_account())
    if account.get("error"):
        raise ScholarError(f"SerpApi: {config.redact(account['error'])}")
    with store.connect() as db:
        used = db.execute("SELECT COUNT(*) FROM scholar_usage WHERE at > datetime('now','-31 days')").fetchone()[0]
    limit = config.serpapi_monthly_limit()
    reported = account.get("total_searches_left", account.get("plan_searches_left"))
    left = max(0, limit - used)
    return {"left": left if reported is None else min(left, int(reported)), "reported_by_serpapi": reported,
            "sent_by_this_tool_in_31_days": used, "monthly_limit": limit, "run_limit": config.serpapi_run_limit()}


class Budget:
    """Allows live searches up to the run limit and the remaining quota; zero means cache only."""

    def __init__(self, live: bool):
        self.allowed = min(config.serpapi_run_limit(), quota()["left"]) if live else 0
        self.sent = 0

    def take(self) -> bool:
        if self.sent >= self.allowed:
            return False
        self.sent += 1
        return True


def cached(query: str, year_from: int, page: int = 0) -> list[dict] | None:
    with store.connect() as db:
        r = db.execute("SELECT results FROM scholar_cache WHERE query=? AND year_from=? AND page=?",
                       (query, year_from, page)).fetchone()
    return json.loads(r[0]) if r else None


def search(query: str, year_from: int, budget: Budget, refresh: bool = False, page: int = 0) -> list[dict] | None:
    """One page of 20 results. Cached answers are free; a live one costs one search.

    Returns None when there is no cached answer and the budget does not allow a request.
    """
    hit = cached(query, year_from, page)
    if hit is None or refresh:
        if not budget.take():
            return None if hit is None else _papers(hit)
        with store.connect() as db:  # counted before sending, so a crash can never hide a request
            db.execute("INSERT INTO scholar_usage(query) VALUES(?)", (query,))
        data = _call(_client({"q": query, "num": 20, "start": 20 * page, "hl": "en", "as_ylo": year_from}).get_dict)
        if data.get("error") and "hasn't returned any results" not in data["error"]:
            raise ScholarError(f"SerpApi: {config.redact(data['error'])}")
        hit = data.get("organic_results") or []
        with store.connect() as db:
            db.execute("INSERT OR REPLACE INTO scholar_cache(query,year_from,page,results) VALUES(?,?,?,?)",
                       (query, year_from, page, json.dumps(hit)))
    return _papers(hit)


def _papers(results: list[dict]) -> list[dict]:
    return [p for p in map(parse_result, results) if p]

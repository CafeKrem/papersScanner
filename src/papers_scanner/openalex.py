"""OpenAlex access through pyalex, with cost accounting."""
from __future__ import annotations

import pyalex
from pyalex import Works, invert_abstract

from . import config, venues

FIELDS = ["id", "doi", "title", "publication_year", "publication_date", "type", "language",
          "primary_location", "best_oa_location", "open_access", "authorships", "cited_by_count",
          "keywords", "primary_topic", "referenced_works", "abstract_inverted_index", "is_retracted"]


class OpenAlexError(RuntimeError):
    pass


def short(openalex_id: str) -> str:
    return openalex_id.rsplit("/", 1)[-1]


def to_paper(w: dict) -> dict:
    loc = w.get("primary_location") or {}
    source = loc.get("source") or {}
    venue = venues.clean(source.get("display_name") or loc.get("raw_source_name"))
    oa = w.get("best_oa_location") or {}
    authors, institutions = [], []
    for a in w.get("authorships") or []:
        authors.append((a.get("author") or {}).get("display_name") or a.get("raw_author_name") or "?")
        for i in a.get("institutions") or []:
            if i.get("display_name") and i["display_name"] not in institutions:
                institutions.append(i["display_name"])
    inv = w.get("abstract_inverted_index")
    return {
        "id": short(w["id"]),
        "source": "openalex",
        "title": " ".join((w.get("title") or "").split()),
        "abstract": invert_abstract(inv) if inv else None,
        "year": w.get("publication_year"),
        "date": w.get("publication_date"),
        "type": w.get("type"),
        "venue": venue,
        "venue_kind": venues.kind(w.get("type"), source.get("type"), venue),
        "publisher": venues.publisher(source.get("host_organization_name")),
        "issn": " ".join(source.get("issn") or []) or None,
        "doi": (w.get("doi") or "").replace("https://doi.org/", "") or None,
        "url": loc.get("landing_page_url") or w.get("doi") or w["id"],
        "pdf_url": oa.get("pdf_url") or (w.get("open_access") or {}).get("oa_url"),
        "is_oa": int(bool((w.get("open_access") or {}).get("is_oa"))),
        "cited_by_count": w.get("cited_by_count") or 0,
        "authors": authors,
        "institutions": institutions,
        "keywords": [k["display_name"] for k in w.get("keywords") or [] if k.get("display_name")],
        "topic": (w.get("primary_topic") or {}).get("display_name"),
        "language": w.get("language"),
        "retracted": int(bool(w.get("is_retracted"))),
        "references": [short(r) for r in w.get("referenced_works") or []],
    }


class Client:
    def __init__(self):
        key = config.openalex_key()
        if not key:
            raise OpenAlexError("OPENALEX_API_KEY is not set; add it to .env "
                                "(free key: https://openalex.org/settings/api)")
        pyalex.config.api_key = key
        pyalex.config.max_retries = 4
        pyalex.config.retry_backoff_factor = 0.5
        self.requests = 0
        self.cost_usd = 0.0

    def _run(self, query, n_max: int | None) -> tuple[list[dict], int]:
        out, total = [], 0
        try:
            for page in query.select(FIELDS).paginate(per_page=200, n_max=n_max):
                self.requests += 1
                self.cost_usd += page.meta.get("cost_usd") or 0
                total = page.meta.get("count") or 0
                out.extend(to_paper(w) for w in page)
        except Exception as e:
            raise OpenAlexError(f"OpenAlex request failed: {config.redact(e)}") from None
        return out, total

    @staticmethod
    def _window(query, from_date, to_date):
        if from_date:
            query = query.filter(from_publication_date=from_date)
        if to_date:
            query = query.filter(to_publication_date=to_date)
        return query

    def search(self, boolean_query: str, from_date=None, to_date=None, n_max=600, fulltext=False):
        field = "fulltext" if fulltext else "title_and_abstract"
        q = Works().search_filter(**{field: boolean_query})
        return self._run(self._window(q, from_date, to_date), n_max)

    def citing(self, ids: list[str], from_date=None, to_date=None, n_max=4000) -> list[dict]:
        out = []
        for i in range(0, len(ids), 50):
            q = Works().filter_or(cites=ids[i:i + 50])
            out += self._run(self._window(q, from_date, to_date), n_max)[0]
        return out

    def by_ids(self, ids: list[str]) -> list[dict]:
        out = []
        for i in range(0, len(ids), 80):
            out += self._run(Works().filter_or(openalex=ids[i:i + 80]), 200)[0]
        return out

    def by_title(self, title: str) -> list[dict]:
        clean = " ".join("".join(c if c.isalnum() else " " for c in title).split())
        return self._run(Works().search_filter(title=clean), 5)[0] if clean else []

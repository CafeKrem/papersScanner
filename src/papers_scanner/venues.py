"""Where a paper was published: a clean venue name and a kind of publication."""
from __future__ import annotations

import re

KINDS = {
    "journal": "Journal or magazine",
    "conference": "Conference",
    "preprint": "Preprint or repository",
    "thesis": "Thesis",
    "report": "Report or standard",
    "book": "Book",
    "unknown": "Not identified",
}
_BY_TYPE = {"dissertation": "thesis", "preprint": "preprint", "report": "report", "standard": "report",
            "conference-paper": "conference", "conference-abstract": "conference",
            "book": "book", "book-chapter": "book", "reference-entry": "book"}
_BY_SOURCE = {"journal": "journal", "conference": "conference", "repository": "preprint",
              "book series": "book", "ebook platform": "book"}


def clean(name: str | None) -> str | None:
    """Drop the edition from a name: '2025 IEEE 36th International Symposium…' -> 'IEEE International Symposium…'."""
    name = re.sub(r"^\s*(?:19|20)\d{2}\s+|\b\d+(?:st|nd|rd|th)\s+(?:Annual\s+)?", "", name or "")
    name = re.sub(r"^(?:Available at )?(arXiv|SSRN)\b.*", r"\1", " ".join(name.split()), flags=re.I)
    return name.strip(" ,-") or None


def publisher(name: str | None) -> str | None:
    """One name per publisher: OpenAlex lists some IEEE societies and company forms separately."""
    if not name:
        return None
    if name.startswith("IEEE ") or name == "Institute of Electrical and Electronics Engineers":
        return "IEEE"
    return {"Multidisciplinary Digital Publishing Institute": "MDPI", "Association for Computing Machinery": "ACM",
            "Elsevier BV": "Elsevier", "Springer Science+Business Media": "Springer", "Springer Nature": "Springer",
            "Springer International Publishing": "Springer", "Nature Portfolio": "Springer"}.get(name, name)


def kind(work_type: str | None, source_type: str | None, name: str | None) -> str:
    """The type of the work decides first, then the type of its source, then the words in the name."""
    if work_type in _BY_TYPE:
        return _BY_TYPE[work_type]
    if source_type in _BY_SOURCE:
        return _BY_SOURCE[source_type]
    for pattern, found in ((r"arxiv|ssrn|techrxiv|preprint|repository", "preprint"),
                           (r"conference|symposium|workshop|congress|proceedings", "conference"),
                           (r"journal|transactions|letters|magazine|ieee access|学报|논문지", "journal")):
        if re.search(pattern, name or "", re.I):
            return found
    return "unknown"


_SMALL = {"the", "of", "on", "and", "in", "for", "a", "an", "ieee", "acm", "ifip", "international", "annual", "vts", "cic"}
_MAGAZINES = {"ieee network", "ieee internet computing", "ieee wireless communications"}


def title_words(name: str | None) -> frozenset[str]:
    """The words that tell venues apart, without sponsors, small words, plurals and the acronym at the end."""
    name = re.sub(r"\([^()]*\)\s*$", "", (name or "").lower())
    return frozenset(w[:-1] if len(w) > 4 and w.endswith("s") else w
                     for w in re.findall(r"\w+", name) if w not in _SMALL)


def paper_type(work_type: str | None, venue_kind: str | None, name: str | None) -> str:
    """What sort of text it is; journals are split into articles, reviews, letters and magazine articles."""
    if venue_kind != "journal":
        return {"conference": "Conference paper", "book": "Book or chapter"}.get(venue_kind or "", KINDS[venue_kind or "unknown"])
    if work_type == "review":
        return "Review article"
    if "magazine" in (name or "").lower() or (name or "").lower() in _MAGAZINES:
        return "Magazine article"
    return "Letter" if re.search(r"\bletters\b", name or "", re.I) else "Journal article"

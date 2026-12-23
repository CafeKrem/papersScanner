"""Rank of the journal or conference a paper appeared in, read from published lists.

Journals: Scimago quartiles (Q1 is the top quarter of a field), matched by ISSN, then by title.
Conferences: the CORE/ICORE list (A*, A, B, C), matched by title or acronym.
A venue that is not matched with confidence stays without a rank; nothing is guessed.
"""
from __future__ import annotations

import csv
import re
from pathlib import Path

from .venues import title_words

JOURNAL_RANKS = ("Q1", "Q2", "Q3", "Q4")
CONFERENCE_RANKS = ("A*", "A", "B", "C")
TOP = ("A*", "A", "Q1")
_EDITION = re.compile(r"^(?:I?CORE|ERA)\s?\d{4}$", re.I)


def _issns(text: str | None) -> list[str]:
    return re.findall(r"\b\d{7}[\dX]\b", (text or "").upper().replace("-", ""))


def _scimago(path: Path) -> list[tuple]:
    """The file behind "Download data" on scimagojr.com: separated by semicolons, with a header."""
    year = re.search(r"(?:19|20)\d{2}", path.stem)
    out = []
    with path.open(encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f, delimiter=";"):
            r = {(k or "").strip().lower(): v for k, v in r.items()}
            if r.get("sjr best quartile") in JOURNAL_RANKS:
                out.append(("journal", r["title"], None, " ".join(_issns(r["issn"])), r["sjr best quartile"],
                            r.get("categories"), f"Scimago {year[0]}" if year else "Scimago"))
    return out


def _core(path: Path) -> list[tuple]:
    """The file behind "Export" on portal.core.edu.au/conf-ranks: id, title, acronym, edition, rank, ..."""
    out = []
    with path.open(encoding="utf-8-sig", newline="") as f:
        for r in csv.reader(f):
            r = [c.strip() for c in r]
            at = next((i for i, c in enumerate(r) if _EDITION.match(c)), None)
            if at is not None and 2 <= at < len(r) - 1 and r[at + 1] in CONFERENCE_RANKS:
                out.append(("conference", r[at - 2], r[at - 1], "", r[at + 1], None, r[at].upper()))
    if len({r[6] for r in out}) > 1:
        raise ValueError("the file mixes several editions; choose one edition on the CORE site before exporting")
    return out


def load(db, path: Path) -> dict:
    """Replace one list (journals or conferences) with the content of `path`, then rank every paper again."""
    if not path.is_file():
        raise ValueError(f"no such file: {path}")
    with path.open(encoding="utf-8-sig", errors="replace") as f:
        scimago = "sjr best quartile" in f.readline().lower()
    rows = _scimago(path) if scimago else _core(path)
    if not rows:
        raise ValueError(f"{path.name} is neither a Scimago journal file nor a CORE conference export")
    db.execute("DELETE FROM rankings WHERE kind=?", (rows[0][0],))
    db.executemany("INSERT INTO rankings(kind,title,acronym,issns,rank,fields,edition) VALUES(?,?,?,?,?,?,?)", rows)
    return {"list": rows[0][0], "edition": rows[0][6], "entries": len(rows), "papers_ranked": apply(db)}


def editions(db) -> dict[str, str]:
    return dict(db.execute("SELECT kind, MIN(edition) FROM rankings GROUP BY kind").fetchall())


def _title(name: str | None) -> str:
    """Journal titles must be equal word for word: 'Journal of X' and 'International Journal of X' are two journals."""
    return " ".join(w for w in re.findall(r"\w+", (name or "").lower().replace("&", " and ")) if w != "the")


def _unique(pairs) -> dict:
    """Keep a key only when all its entries agree on one venue: an ambiguous name must not get a rank."""
    out: dict = {}
    for key, r in pairs:
        if key:
            out[key] = r if key not in out or out[key] is r else None
    return out


class Matcher:
    def __init__(self, rows: list[dict]):
        journals = [r for r in rows if r["kind"] == "journal"]
        conferences = [r for r in rows if r["kind"] == "conference"]
        self.issn = {i: r for r in journals for i in r["issns"].split()}
        self.journal = _unique((_title(r["title"]), r) for r in journals)
        self.conference = _unique((title_words(r["title"]), r) for r in conferences)
        self.acronyms: dict[str, list[dict]] = {}
        for r in conferences:
            self.acronyms.setdefault((r["acronym"] or "").lower(), []).append(r)

    def find(self, kind: str | None, name: str | None, issn: str | None) -> dict | None:
        if kind == "journal":
            return next((self.issn[i] for i in _issns(issn) if i in self.issn), None) or self.journal.get(_title(name))
        if kind != "conference" or not name:
            return None
        words = title_words(name)
        if self.conference.get(words):
            return self.conference[words]
        if re.search(r"workshop|wkshp", name, re.I):  # the rank of a conference does not cover its workshops
            return None
        short = re.search(r"\(([^()]+)\)\s*$", name)
        found = self.acronyms.get((short[1] if short else name).strip().lower(), []) if short or " " not in name else []
        if short:  # different conferences share acronyms, so most words of the title must agree too
            found = [r for r in found if len(words & (t := title_words(r["title"]))) >= .6 * len(words | t)]
        return found[0] if len(found) == 1 else None


def apply(db) -> int:
    """Write the rank and the fields of its venue on every paper."""
    m = Matcher([dict(r) for r in db.execute("SELECT * FROM rankings")])
    rows = [(r["id"], m.find(r["venue_kind"], r["venue"], r["issn"]))
            for r in db.execute("SELECT id, venue_kind, venue, issn FROM papers").fetchall()]
    db.executemany("UPDATE papers SET venue_rank=?, venue_fields=? WHERE id=?",
                   [(r and r["rank"], r and r["fields"], i) for i, r in rows])
    return sum(r is not None for _, r in rows)

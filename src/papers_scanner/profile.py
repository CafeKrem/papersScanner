"""Research profiles: a YAML file that says what to search and what counts as on-topic."""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field, fields
from datetime import date
from functools import cached_property

import yaml

from . import config

NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,60}$")


class ProfileError(ValueError):
    """The profile is missing or invalid; the message says how to fix it."""


def compile_term(term: str) -> re.Pattern[str]:
    """Turn a profile term into a regex.

    - "re:..." is used as a raw, case-insensitive regex
    - ALL-CAPS terms (CHO, DAPS) match case-sensitively, so "ProSe" is never "prose"
      when it is written with "cs:" in front
    - everything else is case-insensitive, tolerates hyphen/space/slash and plurals
    """
    if term.startswith("re:"):
        return re.compile(term[3:], re.I)
    case_sensitive = term.startswith("cs:")
    if case_sensitive:
        term = term[3:]
    elif len(term) <= 6 and term.isupper():
        case_sensitive = True
    words = [re.escape(w) for w in re.split(r"[\s\-‐-―/]+", term.strip()) if w]
    if not words:
        raise ProfileError(f"empty term: {term!r}")
    body = r"[\s\-‐-―/]*".join(words) if len(words) > 1 else words[0]
    return re.compile(rf"(?<!\w){body}(?:s|es)?(?!\w)", 0 if case_sensitive else re.I)


@dataclass
class Profile:
    name: str
    title: str
    description: str = ""
    from_date: str = "2024-01-01"
    to_date: str | None = None
    # OpenAlex boolean queries, run on title + abstract
    queries: list[str] = field(default_factory=list)
    # OpenAlex boolean queries, run on full text; a hit is recorded as release evidence
    release_fulltext_queries: list[str] = field(default_factory=list)
    # Google Scholar queries (only used when SERPAPI_API_KEY is set)
    scholar_queries: list[str] = field(default_factory=list)
    # name -> {weight, terms}; matched locally against title + abstract
    concepts: dict[str, dict] = field(default_factory=dict)
    # on-topic if ANY of these sets of concepts is fully matched
    require: list[list[str]] = field(default_factory=list)
    exclude: list[str] = field(default_factory=list)
    min_relevance: float = 0.0  # 0-100; on-topic papers scoring below this are dropped
    exclude_types: list[str] = field(
        default_factory=lambda: ["dataset", "software", "paratext", "peer-review", "erratum",
                                 "retraction", "editorial", "grant", "supplementary-materials"])
    # release handling
    min_release: int | None = None
    release_features: dict[str, list[str]] = field(default_factory=dict)
    # crawling limits
    max_per_query: int = 600
    citation_rounds: int = 1
    background_min_shared: int = 3
    max_background: int = 150
    # clustering
    min_clusters: int = 4
    max_clusters: int = 8
    # words that define the whole topic: counted in the bag of words, ignored when clustering
    topic_words: list[str] = field(default_factory=list)
    # acronym -> expansion, case-sensitive, so both spellings count as one term
    synonyms: dict[str, str] = field(default_factory=dict)

    def validate(self) -> "Profile":
        if not NAME_RE.match(self.name or ""):
            raise ProfileError(f"invalid profile name {self.name!r}: use lowercase letters, digits, - and _")
        if not self.queries:
            raise ProfileError("a profile needs at least one entry in `queries`")
        for q in self.queries + self.release_fulltext_queries:
            if "," in q or "|" in q:
                raise ProfileError(f"query {q!r} contains ',' or '|', which OpenAlex treats as filter "
                                   "syntax; use AND / OR / NOT instead")
        for d in (self.from_date, self.to_date):
            if d:
                try:
                    date.fromisoformat(str(d))
                except ValueError:
                    raise ProfileError(f"date {d!r} is not YYYY-MM-DD") from None
        if not self.concepts:
            raise ProfileError("a profile needs `concepts` so that off-topic hits can be filtered out")
        for cname, c in self.concepts.items():
            if not isinstance(c, dict) or not c.get("terms"):
                raise ProfileError(f"concept {cname!r} needs a non-empty `terms` list")
        for group in self.require:
            for cname in group:
                if cname not in self.concepts and cname != "release":
                    raise ProfileError(f"`require` refers to unknown concept {cname!r}")
        if not 2 <= self.min_clusters <= self.max_clusters:
            raise ProfileError("need 2 <= min_clusters <= max_clusters")
        try:
            self.compiled  # noqa: B018  (compiles every regex)
        except re.error as e:
            raise ProfileError(f"bad regex in profile: {e}") from None
        return self

    @cached_property
    def compiled(self) -> dict:
        return {
            "concepts": {n: (float(c.get("weight", 1)), [(t, compile_term(t)) for t in c["terms"]])
                         for n, c in self.concepts.items()},
            "exclude": [compile_term(t) for t in self.exclude],
            "features": {n: [compile_term(t) for t in terms] for n, terms in self.release_features.items()},
        }

    def to_dict(self) -> dict:
        return asdict(self)


def path_for(name: str):
    if not NAME_RE.match(name or ""):
        raise ProfileError(f"invalid profile name {name!r}: use lowercase letters, digits, - and _")
    return config.PROFILE_DIR / f"{name}.yaml"


def from_dict(data: dict) -> Profile:
    known = {f.name for f in fields(Profile)}
    unknown = set(data) - known
    if unknown:
        raise ProfileError(f"unknown profile field(s) {sorted(unknown)}; allowed: {sorted(known)}")
    data = {k: (v.isoformat() if isinstance(v, date) else v) for k, v in data.items()}
    if "name" not in data or "title" not in data:
        raise ProfileError("a profile needs `name` and `title`")
    return Profile(**data).validate()


def load(name: str) -> Profile:
    path = path_for(name)
    if not path.exists():
        raise ProfileError(f"no profile named {name!r}; available: {', '.join(names()) or 'none'}")
    return from_dict(yaml.safe_load(path.read_text(encoding="utf-8")) or {})


def save(profile: Profile, overwrite: bool = False):
    profile.validate()
    path = path_for(profile.name)
    if path.exists() and not overwrite:
        raise ProfileError(f"profile {profile.name!r} already exists; pass overwrite=true to replace it")
    config.PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(profile.to_dict(), sort_keys=False, allow_unicode=True, width=110),
                    encoding="utf-8")
    return path


def names() -> list[str]:
    return sorted(p.stem for p in config.PROFILE_DIR.glob("*.yaml"))


# --- relevance and release tagging ------------------------------------------------------------

RELEASE_RE = re.compile(r"\b(?:release|rel)[\s\-‐-―.]*(\d{2})\b|\bR(1[5-9]|2[0-2])\b(?=[^\w]|$)", re.I)
RELEASE_RANGE_RE = re.compile(
    r"\breleases?\s*(\d{2})\s*(?:,|and|to|through|-|–|/|&)\s*(?:rel(?:ease)?[\s\-.]*)?(\d{2})\b", re.I)


def releases_mentioned(text: str) -> set[int]:
    found = {int(a or b) for a, b in RELEASE_RE.findall(text)}
    for a, b in RELEASE_RANGE_RE.findall(text):
        found |= {int(a), int(b)}
    return {r for r in found if 8 <= r <= 23}


def assess(profile: Profile, title: str, abstract: str | None) -> dict:
    """Decide whether a paper is on-topic, score it 0-100, and collect release evidence."""
    title, abstract = title or "", abstract or ""
    text = f"{title}. {abstract}"
    rules = profile.compiled
    matched: dict[str, list[str]] = {}
    score = best = 0.0
    for name, (weight, terms) in rules["concepts"].items():
        best += weight * 3
        hits = [t for t, rx in terms if rx.search(text)]
        if hits:
            matched[name] = [h.removeprefix("re:").removeprefix("cs:") for h in hits]
            in_title = any(rx.search(title) for _, rx in terms)
            mentions = sum(len(rx.findall(abstract)) for _, rx in terms)
            score += weight * ((1.5 if in_title else 0) + min(mentions, 3) / 2)
    releases = releases_mentioned(text)
    features = [n for n, terms in rules["features"].items() if any(rx.search(text) for rx in terms)]
    high = bool(profile.min_release and any(r >= profile.min_release for r in releases))
    have = set(matched) | ({"release"} if high else set())
    ok = any(set(group) <= have for group in profile.require) if profile.require else bool(matched)
    if any(rx.search(text) for rx in rules["exclude"]):
        ok = False
    relevance = round(100 * score / best, 1) if best else 0.0
    return {"on_topic": ok and relevance >= profile.min_relevance, "score": relevance, "matched": matched,
            "releases": sorted(releases), "features": features}


TIERS = {
    "explicit": "names the target release or later in title/abstract",
    "fulltext": "names the target release or later in the full text",
    "feature": "studies a feature introduced in the target release",
    "older": "title/abstract only names earlier releases",
    "era": "published in the release window, no release named",
    "background": "cited foundation, usually older than the window",
}


def release_tier(profile: Profile, releases: list[int], features: list[str], fulltext_hit: bool) -> str:
    if not profile.min_release:
        return "era"
    if any(r >= profile.min_release for r in releases):
        return "explicit"
    if fulltext_hit:
        return "fulltext"
    if features:
        return "feature"
    return "older" if releases else "era"

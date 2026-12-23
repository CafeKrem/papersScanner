"""Bag of words: tokenising, term counts, and the terms that set a group of papers apart."""
from __future__ import annotations

import re

import numpy as np
from sklearn.feature_extraction.text import ENGLISH_STOP_WORDS, CountVectorizer

ACADEMIC = """
paper papers study studies propose proposed proposes proposing present presented presents result results show
shows shown showed demonstrate demonstrates demonstrated approach approaches method methods based using use used
uses novel new existing various different significant significantly improve improved improves improvement
improvements performance performances simulation simulations evaluate evaluated evaluation analysis analyze
analyzed investigate investigated provide provides provided providing achieve achieved achieves achieving compare
compared comparison consider considered considering however moreover furthermore additionally addition thus
therefore respectively work works article research introduce introduced introduces address addressed addresses
addressing challenge challenges issue issues problem problems solution solutions scheme schemes increase
increased increases increasing reduce reduced reduces reducing reduction high higher low lower large small able
ensure ensures ensuring enable enables enabled enabling effective effectively effectiveness efficient efficiently
efficiency important key main major recent recently finally first second third include includes including
included develop developed development discuss discussed focus focuses focused highlight offer offers require
required requires requirement requirements need needs make makes making given known term terms number case cases
scenario scenarios condition framework technology technologies technique techniques aim aims aspect aspects
explore explores exploring overall potential particularly specific specifically outperform outperforms state art
abstract introduction conclusion et al ieee rights reserved copyright springer elsevier author authors chapter
thesis dissertation book figure table section http https www doi org com percent e.g i.e vs versus critical
crucial essential leading lead leads play role widely generation fifth sixth 5g 6g nr g b5g wireless network
networks communication communications mobile cellular user users equipment ue ues 3gpp radio ms db khz mhz
""".split()
STOP = set(ENGLISH_STOP_WORDS) | set(ACADEMIC)
SPELLING = {"handoff": "handover", "hand-over": "handover", "signalling": "signaling", "modelling": "modeling",
            "satellites": "satellite", "vehicles": "vehicle", "optimisation": "optimization", "v2x": "v2x"}
TOKEN = re.compile(r"[a-z0-9]*[a-z][a-z0-9]*(?:[-/_][a-z0-9]+)*")
PLURAL_ACRONYM = re.compile(r"\b([A-Z][A-Za-z]*[A-Z])s\b")
# Some records carry a second abstract in another language. Those sentences would otherwise form
# a cluster of their own, so sentences dominated by foreign function words are skipped.
FOREIGN = set("""der die das und ein eine einer von zu mit auf für im ist den dem des wird werden durch auch nicht
sich als bei nach el los las una para por con que del se su es como más son al le les une des du et est dans pour
par sur avec qui aux sont cette ces il o os um uma não em da dos das na no pelo della di il che per sono nel è
och att som av för med till den""".split()) - {"as", "no", "has", "per", "on", "in", "a", "to", "al", "et"}
STOP |= {w for w in FOREIGN if len(w) > 2 and w not in {"net", "dem"}}
ENGLISH = set("the of and to in is for that with this are by on we as an be from it which can at or our".split())


def english_sentences(doc: str) -> list[str]:
    out = []
    for sentence in re.split(r"[.;:!?()\n]", doc):
        words = re.findall(r"[^\W\d_]+", sentence.lower())
        foreign = sum(w in FOREIGN for w in words)
        if foreign < 2 or foreign <= sum(w in ENGLISH for w in words):
            out.append(sentence)
    return out


def singular(w: str) -> str:
    if len(w) > 4 and w.endswith("ies"):
        return w[:-3] + "y"
    if len(w) > 4 and w.endswith("s") and not w.endswith(("ss", "us", "is", "ics", "as")):
        return w[:-1]
    return w


def tokenize(text: str) -> list[str]:
    out = []
    for t in TOKEN.findall(PLURAL_ACRONYM.sub(r"\1", text).lower()):
        t = SPELLING.get(t, t)
        out.append(SPELLING.get(singular(t), singular(t)))
    return out


def analyzer(synonyms: dict[str, str] | None = None):
    """Unigrams and bigrams; a bigram never bridges a stop word or a sentence end.

    `synonyms` maps an acronym (case-sensitive) to its expansion, e.g. CHO -> conditional handover.
    Both spellings become one token, so a multi-word concept is counted as a unit.
    """
    stop = STOP | {singular(w) for w in STOP}
    expand = []
    for short, full in (synonyms or {}).items():
        unit = f" {re.sub(r'[ ]+', '_', full.lower())} "
        spelled = r"[\s-]+".join(re.escape(w) for w in re.split(r"[\s-]+", full))
        expand.append((re.compile(rf"(?<![\w-])(?:(?i:{spelled})|{re.escape(short)})s?(?![\w-])"), unit))

    def ignored(tok: str) -> bool:
        return len(tok) < 2 or all(part in stop or len(part) < 2 for part in re.split(r"[-/_]", tok))

    def analyze(doc: str) -> list[str]:
        grams = []
        # "conditional handover (CHO)" defines the acronym: drop it so it is not counted twice
        doc = re.sub(r"\(\s*[A-Z][\w/-]{1,7}\s*\)", " ", doc)
        for sentence in english_sentences(doc):
            for rx, full in expand:
                sentence = rx.sub(full, sentence)
            prev = None
            for tok in tokenize(sentence):
                if ignored(tok):
                    prev = None
                    continue
                grams.append(tok)
                if prev and prev != tok:
                    grams.append(f"{prev} {tok}")
                prev = tok
        return grams

    return analyze


def document(p: dict) -> str:
    """Title counted twice, then the abstract."""
    return f"{p['title']}. {p['title']}. {p.get('abstract') or ''}"


def count_matrix(papers: list[dict], synonyms: dict[str, str] | None = None, min_df: int = 2, plain: bool = False):
    """Return (papers x terms count matrix, vocabulary). `plain` counts the title once."""
    docs = [f"{p['title']}. {p.get('abstract') or ''}" if plain else document(p) for p in papers]
    vec = CountVectorizer(analyzer=analyzer(synonyms), min_df=min(min_df, max(1, len(docs) // 2)))
    try:
        x = vec.fit_transform(docs)
    except ValueError:  # empty vocabulary
        return np.zeros((len(docs), 0)), np.array([])
    return x.tocsr(), vec.get_feature_names_out()


def without(vocab, topic_words: list[str]) -> np.ndarray:
    """Mask of the terms that contain none of the words that define the whole topic."""
    topic = {"_".join(singular(p) for p in w.lower().split()) for w in topic_words}
    return np.array([not (set(t.split()) & topic) for t in vocab], dtype=bool)


def pretty(term: str) -> str:
    return term.replace("_", " ")


def drop_fragments(ranked: list[tuple[str, float]], counts: dict[str, float], ratio: float = 0.7):
    """Remove a single word when a bigram containing it accounts for most of its uses."""
    kept_bigrams = [t for t, _ in ranked if " " in t]
    out = []
    for t, v in ranked:
        if " " not in t and any(t in b.split() and counts[b] >= ratio * counts[t] for b in kept_bigrams):
            continue
        out.append((t, v))
    return out


def distinctive(x, vocab, groups: np.ndarray, top: int = 15) -> dict[int, list[tuple[str, float]]]:
    """Class-based TF-IDF: terms frequent in one group and spread over its papers, rare elsewhere."""
    out = {}
    ids = [g for g in np.unique(groups) if g >= 0]
    tf = np.vstack([np.asarray(x[groups == g].sum(axis=0)).ravel() for g in ids]).astype(float)
    df = np.vstack([np.asarray((x[groups == g] > 0).mean(axis=0)).ravel() for g in ids])
    norm = tf / np.maximum(tf.sum(axis=1, keepdims=True), 1)
    idf = np.log(1 + tf.sum(axis=1).mean() / np.maximum(tf.sum(axis=0), 1))
    # lift: how much more often this group's papers use the term than the average group
    lift = df / np.maximum(df.mean(axis=0, keepdims=True), 1e-9)
    score = norm * idf * np.sqrt(df) * lift
    for row, g in enumerate(ids):
        order = np.argsort(-score[row])[: top * 3]
        ranked = [(str(vocab[i]), float(score[row, i])) for i in order if score[row, i] > 0]
        counts = {str(vocab[i]): tf[row, i] for i in order}
        out[int(g)] = [(pretty(t), v) for t, v in drop_fragments(ranked, counts)[:top]]
    return out

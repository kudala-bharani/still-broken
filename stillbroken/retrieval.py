"""Rank pointers to upstream tests. No source code, runner or network access."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from functools import lru_cache
import hashlib
import json
from math import hypot, log, log1p
from pathlib import Path
import re

from .embeddings import encode

INDEX = Path(__file__).with_name("test-index.json")
INDEX_DIGEST = "671b3a931c43d2baee540c9e298f1accda4d7231d0e2a6b0b1445c2dfa403ccc"
CURRENT = {"click": "8.5.1", "jsonpath-ng": "1.18.0", "pydash": "8.1.0"}
MODES = ("keyword", "dense", "hybrid")
DENSE_THRESHOLD = 0.30
_STOP = frozenset(
    """
a about after all also an and any are as at be because been before being but by can
cannot case click cli code could def did do does doing each example expect expected
for from get getting got had has have here how if in into is issue it its jsonpath
library me my need no not of on or our package please problem pydash python report
return returns run running same see should so some test tests than that the their
there these they this to try use used using version was we what when where which
while why will with would you your bug reproduction repro still latest new now
traceback windows macos linux py python3 tmp line from import https com org
regression regressions wrong work working broken main does failed fails question support unknown
""".split()
)
_REF = re.compile(
    r"https?://\S+|#\d+|\b[vV]?\d+(?:\.\d+){1,4}\b|"
    r"(?<![\w./\\-])(?:[\w.-]+[/\\])*test_[\w.]+(?:::[\w.]+)*|\btests?[/\\][\w/\\.-]+",
    re.I,
)
_WORD = re.compile(r"[A-Za-z][a-zA-Z0-9]{1,63}")
_CAMEL = re.compile(r"(?<=[a-z])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")
_INFLECT = {
    "completions": "completion",
    "autocomplete": "completion",
    "autocompletion": "completion",
    "autocompleting": "completion",
    "completer": "completion",
    "completing": "completion",
    "completed": "completion",
    "complete": "completion",
    "wraps": "wrap",
    "wrapping": "wrap",
    "wrapped": "wrap",
    "widths": "width",
    "formatted": "format",
    "formatting": "format",
    "envvars": "envvar",
    "bool": "boolean",
    "attr": "attribute",
    "str": "string",
    "converted": "convert",
    "converts": "convert",
    "converting": "convert",
    "conversion": "convert",
    "subcommands": "subcommand",
    "invoking": "invoke",
    "invoked": "invoke",
    "parsing": "parse",
    "parsed": "parse",
    "parser": "parse",
    "parses": "parse",
    "prompts": "prompt",
    "prompting": "prompt",
    "prompted": "prompt",
    "arguments": "argument",
    "args": "argument",
    "arg": "argument",
    "indexing": "index",
    "indices": "index",
    "indexes": "index",
    "nested": "nest",
    "nesting": "nest",
    "filtered": "filter",
    "filtering": "filter",
    "rounding": "round",
    "styling": "style",
    "styled": "style",
    "colours": "color",
    "colour": "color",
    "exceptions": "exception",
    "messages": "message",
    "behaviour": "behavior",
    "normalise": "normalize",
    "aliases": "alias",
    "choices": "choice",
    "values": "value",
    "rounded": "round",
}


def _words(text: str) -> list[str]:
    clean = re.sub(r"\benvironment[ _-]+variables?\b", "envvar", _CAMEL.sub(" ", text), flags=re.I)
    clean = re.sub(r"\bcommand[ _-]+line\b", " ", clean, flags=re.I)
    return [w for w in _WORD.findall(clean.lower()) if w not in _STOP]


def _stem(token: str) -> str:
    if token in _INFLECT:
        return _INFLECT[token]
    if len(token) > 4 and token.endswith("s") and not token.endswith(("ss", "us", "is", "gs")):
        return token[:-1]
    return token


def _features(words: list[str]) -> list[str]:
    base = [_stem(t) for t in words]
    return base + [a + " " + b for a, b in zip(base, base[1:]) if a != b]


@dataclass(frozen=True)
class Doc:
    test: dict
    vector: tuple[float, ...]
    terms: dict[str, float]
    labels: dict[str, str]
    size: float


def _describe(test: dict) -> Doc:
    weights: Counter[str] = Counter()
    labels = {}
    title = test["name"].replace("::", " ")
    module = test["path"].split("/")[-1].removesuffix(".py")
    for identifiers, weight in [
        ([title], 3.0),
        (test["calls"], 1.9),
        (test["terms"], 0.75),
        ([module], 1.1),
    ]:
        for token in identifiers:
            words = _words(token)
            for item in set(_features(words)):
                weights[item] += weight
            for word in words:
                labels.setdefault(_stem(word), word)
    # Name and module set the subject. Include a small amount of setup
    # context without letting long fixture lists dominate every embedding.
    phrase = _words(title) * 3 + _words(module) + _words(" ".join(test["calls"]))[:10]
    phrase += _words(" ".join(test["terms"]))[:8]
    return Doc(test, encode(" ".join(phrase)), dict(weights), labels, len(weights))


@dataclass(frozen=True)
class Index:
    docs: tuple[Doc, ...]
    version: str
    ref: str
    repo: str
    df: Counter
    avg_size: float
    sizes: Counter
    mean: tuple[float, ...]


def _center(v: tuple[float, ...], mu: tuple[float, ...]) -> tuple[float, ...]:
    if not any(v):
        return v
    values = tuple(x - y for x, y in zip(v, mu, strict=True))
    scale = hypot(*values) or 1.0
    return tuple(x / scale for x in values)


@lru_cache(maxsize=1)
def snapshots():
    data = INDEX.read_bytes()
    if hashlib.sha256(data).hexdigest() != INDEX_DIGEST:
        raise ValueError("Test metadata changed. Verify the pinned index before searching.")
    return {(s["package"], s["version"]): s for s in json.loads(data)["snapshots"]}


@lru_cache(maxsize=4)
def index(package: str, version: str) -> Index:
    snapshot = snapshots().get((package, version))
    if not snapshot:
        raise ValueError("No source index is installed for that release.")
    docs = tuple(_describe(t) for t in snapshot["tests"])
    # Subtract common setup directions separately in each pinned snapshot.
    mean = tuple(sum(column) / len(docs) for column in zip(*(d.vector for d in docs), strict=True))
    docs = tuple(replace(d, vector=_center(d.vector, mean)) for d in docs)
    df = Counter(k for d in docs for k in d.terms)
    return Index(
        docs,
        version,
        snapshot["ref"],
        snapshot["repo"],
        df,
        sum(d.size for d in docs) / len(docs),
        Counter(d.test["path"] for d in docs),
        mean,
    )


def _query(title: str, body: str) -> tuple[list[str], list[str]]:
    # Title weighting works even if the source has tracebacks, CLI transcripts
    # or long dependency lists. Cap repeated terms and the embedding window.
    return _words(_REF.sub(" ", title))[:60], _words(_REF.sub(" ", body))[:1800]


def _scores(idx: Index, title: str, body: str):
    head, text = _query(title, body)
    counts = Counter(_features(text))
    counts.update(_features(head) * 4)
    # Do not let the length of a log outweigh the wording of the title.
    weights = {
        k: (1 + log(min(6, n))) * log1p((len(idx.docs) - idx.df[k] + 0.5) / (idx.df[k] + 0.5))
        for k, n in counts.items()
        if k in idx.df
    }
    query = _center(encode(" ".join(head * 3 + text[:140])), idx.mean)
    keywords, semantics, evidence = [], [], []
    for d in idx.docs:
        c = 1.4 * (0.42 + 0.58 * d.size / idx.avg_size)
        terms = {k: weights[k] * tf * 2.4 / (tf + c) for k, tf in d.terms.items() if k in weights}
        keywords.append(sum(terms[k] for k in sorted(terms)))
        semantics.append(sum(a * b for a, b in zip(query, d.vector)))
        matching = sorted((k for k in terms if k in d.labels), key=lambda k: (-terms[k], k))
        evidence.append([d.labels[k] for k in matching[:6]])
    if len(head) + len(text) < 1:
        semantics = [0.0] * len(idx.docs)
    return keywords, semantics, evidence


def _ranks(scores: list[float], floor: float) -> dict[int, int]:
    """Equal scores receive identical ranks. Suppress absent or very weak matches."""
    rank, last = 0, None
    ranks = {}
    for place, i in enumerate(sorted(range(len(scores)), key=lambda i: -scores[i]), 1):
        if scores[i] <= floor:
            break
        if last != scores[i]:
            rank, last = place, scores[i]
        ranks[i] = rank
    return ranks


@dataclass(frozen=True)
class Hit:
    test: dict
    matches: list[str]
    score: float
    lexical_rank: int | None
    dense_rank: int | None


def rank(idx: Index, title: str, body: str) -> dict[str, list[Hit]]:
    """Produce one representative test per module for each method."""
    keyword, dense, matches = _scores(idx, title, body)
    sparse_rank, dense_rank = _ranks(keyword, 0), _ranks(dense, DENSE_THRESHOLD)
    fusion = [0.0] * len(idx.docs)
    # Decline a hybrid search with no identifier overlap anywhere in the
    # repository. A standalone dense nearest neighbour can be wildly unrelated.
    potential = sparse_rank.keys() | dense_rank.keys() if sparse_rank else set()
    for i in potential:
        # Weighted reciprocal rank fusion. A lexical absence cannot
        # contribute a tie with the bottom of the sparse results.
        if i in sparse_rank:
            fusion[i] += 1.35 / (12 + sparse_rank[i])
        if i in dense_rank:
            fusion[i] += 1 / (12 + dense_rank[i])
    result = {}
    for mode, scores, threshold in (
        ("keyword", keyword, 0),
        ("dense", dense, DENSE_THRESHOLD),
        ("hybrid", fusion, 0),
    ):
        groups = defaultdict(list)
        for i, doc in enumerate(idx.docs):
            if scores[i] > threshold:
                groups[doc.test["path"]].append(i)
        groups_ranked = []
        for ids in groups.values():
            best = sorted(ids, key=lambda i: (-scores[i], idx.docs[i].test["line"]))[:3]
            i = best[0]
            # Use supporting hits in the same file, with a shallow cap so
            # that large files cannot win purely by volume.
            score = sum(weight * scores[j] for weight, j in zip((1, 0.16, 0.06), best))
            groups_ranked.append(
                Hit(idx.docs[i].test, matches[i], round(score, 8), sparse_rank.get(i), dense_rank.get(i))
            )
        result[mode] = sorted(groups_ranked, key=lambda h: (-h.score, h.test["path"]))
    return result

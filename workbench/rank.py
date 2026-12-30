"""Local hybrid retrieval over Python definitions and static test-to-symbol links."""

from __future__ import annotations

from collections import Counter, defaultdict
from copy import deepcopy
from dataclasses import dataclass
import math
import re

from stillbroken import embeddings

_IDENT = re.compile(r"[^\W\d]\w{0,100}")
_CAMEL = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")
_DOTTED = re.compile(r"\b[^\W\d]\w{0,100}(?:\.[^\W\d]\w{0,100}){1,12}\b")
_CALL = re.compile(r"\b([^\W\d]\w{0,100})[ \t]*\(")
_CODE = re.compile(r"[~\x60]([^\W\d]\w{0,100})[~\x60]")
_IMPORTED = re.compile(r"\bfrom[ \t]+([\w.]{1,256})[ \t]+import[ \t]+(\w{1,100})\b")
_ALIAS = re.compile(r"\bimport[ \t]+([\w.]{1,256})[ \t]+as[ \t]+(\w{1,100})\b")
_LOCATION = re.compile(
    r"""(?<![\w./-])([./\w-]{1,512}\.py)\b(?:(?:["']?,[ \t]*line[ \t]+|:|#l)(\d{1,8}))?"""
)
_STOP = frozenset(
    """
    a an the are is be was were should would might and or for from to in on as of by with it this
    that than these those does did have has had i you we they my our using use used when after before
    can could will currently issue bug report expected actual behavior behaviour steps reproduce
    github https com version environment python example code test tests testing file line py
    self cls def return returns class if else elif then try import true false none assert
""".split()
)
_QUERY_CHARS = 32_768
_QUERY_TERMS = 160
_MAX_RESULTS = 50


def _words(text):
    """Keep exact identifiers alongside their natural-language components."""
    for identifier in _IDENT.findall(text):
        lowered = identifier.casefold()
        if lowered not in _STOP and len(lowered) > 1:
            yield lowered
        for component in _CAMEL.sub(" ", identifier).replace("_", " ").casefold().split():
            if len(component) <= 1 or component in _STOP:
                continue
            if component != lowered:
                yield component
            if (
                len(component) > 4
                and component.endswith("s")
                and not component.endswith(("ss", "is", "us"))
            ):
                yield component[:-1]


def _unit(values):
    length = math.hypot(*values)
    return tuple(v / length for v in values) if length else (0.0,) * embeddings.DIMENSIONS


def _center(vector, center):
    if not any(vector):
        return vector
    return _unit([value - offset for value, offset in zip(vector, center)])


def _field_terms(row, body):
    title = " ".join((row.get("owner", ""), row["name"], *row.get("aliases", ())[:4]))
    params = " ".join(p["name"] for p in row.get("params", ()))
    module = row.get("module", row["path"])
    calls = " ".join(row.get("calls", ())[:10])
    counts = Counter()
    for field, boost in (
        (title[:600], 6),
        (module, 2),
        (params[:300], 3),
        (row.get("doc", ""), 3),
        (calls[:800], 3),
        (body[:780], 1),
    ):
        for word, count in Counter(_words(field)).items():
            if word in counts or len(counts) < 96:
                counts[word] += boost * min(count, 3)
    description = " ".join((row["name"], row.get("owner", ""), row.get("doc", "")[:300], calls[:100]))
    return counts, " ".join(_words(description))[:420]


def _qualified(row):
    return ".".join(filter(None, (row.get("module"), row.get("owner"), row["name"])))


def _refs(row):
    if "module" not in row:
        return (row["name"].casefold(),)
    return tuple(ref.casefold() for ref in (_qualified(row), *row["aliases"]))


class _Query:
    def __init__(self, text):
        text = text[:_QUERY_CHARS]
        self.text = text.casefold().replace("\\", "/")
        self.identifiers = frozenset(_IDENT.findall(self.text))
        references = set(_DOTTED.findall(self.text))
        aliases = {alias: origin for origin, alias in _ALIAS.findall(self.text)}
        self.refs = {origin + "." + name for origin, name in _IMPORTED.findall(self.text)}
        self.refs.update(references)
        for reference in references:
            head, _, tail = reference.partition(".")
            if head in aliases:
                self.refs.add(aliases[head] + "." + tail)
        self.locations = [
            (path, int(line) if line else 0) for path, line in _LOCATION.findall(self.text)[:48]
        ]
        self.calls = frozenset(_CALL.findall(self.text))
        self.marked = frozenset(_CODE.findall(self.text))
        self.terms = Counter(list(_words(text))[:_QUERY_TERMS])
        self.vector = embeddings.encode(" ".join(self.terms)[:1000])

    def location(self, row):
        path = row["path"].casefold()
        normalized = path.removeprefix("src/").removeprefix("lib/")
        result = 0.0
        for quoted, line in self.locations:
            if quoted in (path, normalized) or quoted.endswith("/" + normalized):
                bonus = 0.16
            elif quoted == path.rsplit("/", 1)[-1]:
                bonus = 0.09
            else:
                continue
            if line and row["line"] <= line <= row["end"]:
                bonus += 0.39 if row.get("kind") == "class" else 0.56
            result = max(result, bonus)
        return result

    def match(self, references):
        best = 0
        for reference in references:
            name = reference.rsplit(".", 1)[-1]
            if name not in self.identifiers:
                continue
            if reference in self.refs:
                return 1.0
            if reference.count(".") >= 2 and reference.split(".", 1)[1] in self.refs:
                best = max(best, 0.89)
            if reference.count(".") >= 2 and ".".join(reference.split(".")[-2:]) in self.refs:
                best = max(best, 0.85)
            if name in self.calls:
                best = max(best, 0.73)
            elif name in self.marked:
                best = max(best, 0.61)
            elif name not in _STOP and len(name) > 1:
                best = max(best, 0.41 if "_" in name else 0.25)
        return best


@dataclass
class _Hit:
    row: dict
    score: float
    signals: dict

    def result(self):
        result = deepcopy(self.row)
        result["score"] = round(self.score, 6)
        result["signals"] = self.signals
        return result


def _rrf(scores):
    # Weighted reciprocal-rank fusion keeps embedding scale independent of BM25.
    order = sorted((i for i, score in enumerate(scores) if score > 0), key=lambda i: -scores[i])
    return {idx: 10 / (10 + rank) for rank, idx in enumerate(order[:100])}


class _Corpus:
    def __init__(self, rows, lines):
        self.rows = tuple(rows)
        self.refs = [_refs(row) for row in rows]
        posts = defaultdict(list)
        lengths = []
        vectors = []
        for i, row in enumerate(rows):
            body = "\n".join(lines[row["path"]][row["line"] - 1 : min(row["end"], row["line"] + 17)])
            terms, description = _field_terms(row, body)
            for term, freq in terms.items():
                posts[term].append((i, freq))
            lengths.append(sum(terms.values()))
            vectors.append(embeddings.encode(description))

        self.center = (0.0,) * embeddings.DIMENSIONS
        if len(vectors) >= 4:
            self.center = tuple(sum(axis) / len(vectors) for axis in zip(*vectors))
        self.vectors = tuple(_center(vector, self.center) for vector in vectors)
        average = sum(lengths) / len(rows) if rows and any(lengths) else 1
        self.weights = {}
        for term, postings in posts.items():
            idf = math.log1p((len(rows) - len(postings) + 0.5) / (len(postings) + 0.5))
            self.weights[term] = [
                (i, idf * count * 2.2 / (count + 1.2 * (0.25 + 0.75 * lengths[i] / average)))
                for i, count in postings
            ]

    def rank(self, query):
        lexical = [0.0] * len(self.rows)
        for term, count in query.terms.items():
            for i, weight in self.weights.get(term, ()):
                lexical[i] += weight * (1 + math.log(min(count, 4)))
        vector = _center(query.vector, self.center)
        similarities = [sum(map(float.__mul__, vector, doc)) for doc in self.vectors]
        dense = [max(0.0, sim - 0.12) for sim in similarities]
        lexical_rank, dense_rank = _rrf(lexical), _rrf(dense)
        hits = []
        for i, row in enumerate(self.rows):
            match = query.match(self.refs[i])
            location = query.location(row)
            score = (
                0.39 * lexical[i] / (lexical[i] + 5)
                + 0.16 * dense[i]
                + 0.08 * lexical_rank.get(i, 0)
                + 0.04 * dense_rank.get(i, 0)
                + 0.58 * match
                + location
            )
            hits.append(
                _Hit(
                    row,
                    score,
                    {
                        "bm25": round(lexical[i], 4),
                        "cosine": round(similarities[i], 4),
                        "reference": match,
                        "file": bool(location),
                        "line": location > 0.16,
                    },
                )
            )
        return hits


def _order(hits):
    return sorted(
        (hit for hit in hits if hit.score > 0), key=lambda h: (-h.score, h.row["path"], h.row["line"])
    )


class Ranking:
    def __init__(self, symbols, tests, texts):
        lines = {path: text.split("\n") for path, text in texts.items()}
        self._symbols = _Corpus(symbols, lines)
        self._tests = _Corpus(tests, lines)

    def symbols(self):
        return deepcopy(self._symbols.rows)

    def search(self, text: str, limit: int) -> dict:
        if not isinstance(text, str) or not text.strip() or type(limit) is not int or limit < 1:
            return {"symbols": [], "tests": []}
        query = _Query(text)
        limit = min(limit, _MAX_RESULTS)
        symbols, tests = self._symbols.rank(query), self._tests.rank(query)

        # One pass in each direction avoids reinforcing a previous boost.
        named_tests = {}
        for hit in _order(tests)[:5]:
            if hit.signals["reference"] or hit.signals["file"]:
                for name in hit.row["calls"]:
                    named_tests.setdefault(name, hit.row["name"])
        top = {
            _qualified(hit.row): hit.score / (1 + i * 0.35)
            for i, hit in enumerate(_order(symbols)[:8])
            if hit.score >= 0.18
        }
        for hit in tests:
            related = [name for name in hit.row["calls"] if name in top]
            if related:
                best = max(related, key=top.get)
                hit.score += 0.44 * min(1.0, top[best])
                hit.signals["linked_symbol"] = best
        for hit in symbols:
            name = _qualified(hit.row)
            if name in named_tests:
                hit.score += 0.32
                hit.signals["linked_test"] = named_tests[name]
        return {
            "symbols": [hit.result() for hit in _order(symbols)[:limit]],
            "tests": [hit.result() for hit in _order(tests)[:limit]],
        }

"""Small supervised text classifier. Fitting and inference are entirely local."""

from __future__ import annotations

import math
import random
import re
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass
from functools import lru_cache

from ._examples import EXAMPLES

MODEL_VERSION = "pa-tfidf-2"
_STOPWORDS = frozenset("""
a an and are as at be after before by can could did do does for from had has have
i if in into is it its of on or should than that the then there this to was we were
when which with would you my our your so bug behavior current expected actual
example issue reproduction reproduce version versions using used use python click
jsonpath ng pydash import def print self https github com helpfully please code
the following running command application app latest report linked upgrade upgrading
""".split())
_INFLECT = {
    "boolean": "bool", "booleans": "bool", "switch": "flag", "switches": "flag",
    "optionally": "optional", "optionals": "optional", "arg": "argument",
    "updated": "update", "updating": "update", "filtered": "filter", "filtering": "filter",
    "changed": "change", "indexed": "index", "indexes": "index", "indices": "index",
    "values": "value", "keys": "key", "array": "list", "arrays": "list",
    "str": "string", "text": "string", "dict": "dictionary", "integers": "int",
    "integer": "int", "floating": "float", "clamped": "clamp", "clamping": "clamp",
    "boundaries": "bound", "boundary": "bound", "limit": "bound", "limits": "bound",
    "sampling": "sample", "sampled": "sample", "elements": "item", "element": "item",
    "arguments": "argument", "options": "option", "flags": "flag", "strings": "string",
    "lists": "list", "samples": "sample", "items": "item", "fields": "field",
    "converted": "convert", "converting": "convert", "conversion": "convert",
    "exiting": "exit", "exits": "exit", "param": "parameter", "params": "parameter",
    "parameters": "parameter", "failed": "fail", "fails": "fail", "returns": "return",
    "returned": "return", "worked": "work", "works": "work", "throws": "raise",
    "raises": "raise", "zero": "zero", "0": "zero", "paths": "path",
}
_VERSION_OR_ADDRESS = re.compile(
    r"https?://[^\s<>]+|#\d+|\b[vV]?\d+(?:\.\d+){2,}(?:[-+.\w]*)"
)
_TOKEN = re.compile(r"[a-z]{2,36}|(?<![a-z.\d])0(?![a-z.\d])")
_CAMEL = re.compile(r"(?<=[a-z])(?=[A-Z])")
Vector = dict[str, float]


def tokens(report: str) -> list[str]:
    normalized = unicodedata.normalize("NFKC", report)
    normalized = _VERSION_OR_ADDRESS.sub(" ", normalized)
    normalized = _CAMEL.sub(" ", normalized).lower()
    return [
        _INFLECT.get(word, word)
        for word in _TOKEN.findall(normalized) if word not in _STOPWORDS
    ]


def _counts(words: list[str]) -> Counter[str]:
    counts: Counter[str] = Counter(words)
    counts.update(f"{a} {b}" for a, b in zip(words, words[1:]))
    for word in words:
        padded = f"^{word}$"
        counts.update("~" + padded[i:i + 3] for i in range(len(word)))
    return counts


@dataclass(frozen=True)
class Match:
    probe_id: str
    score: float
    excerpt: str
    nearest: float
    classifier: float


def _snippets(text: str) -> list[str]:
    """Verbatim line windows. Large log dumps cannot swamp a useful declaration."""
    parts = []
    for raw in text.splitlines():
        line = raw.strip()
        if len(line) < 8 or line.startswith(("http://", "https://")):
            continue
        if len(line) <= 220:
            parts.append(line)
        else:
            for pos in range(0, len(line), 175):
                snippet = line[pos:pos + 220].strip()
                if len(snippet) >= 8:
                    parts.append(snippet)
    return list(dict.fromkeys(parts))


class Ranker:
    """Multiclass passive-aggressive learning over normalized sparse TF-IDF."""

    def __init__(self, examples: dict[str, tuple[str, ...]]) -> None:
        data = [(label, _counts(tokens(s))) for label, rows in examples.items() for s in rows]
        df = Counter(key for _, counts in data for key in counts)
        self.labels = tuple(examples)
        self.idf = {
            key: (1 + math.log((len(data) + 1) / (1 + count)))
            * (.24 if key.startswith("~") else .70 if " " in key else 1)
            for key, count in df.items()
        }
        vectors = [(label, self._vector(counts)) for label, counts in data]
        self.neighbors: dict[str, list[tuple[int, float]]] = defaultdict(list)
        for index, (_, vector) in enumerate(vectors):
            for key, value in vector.items():
                self.neighbors[key].append((index, value))
        self.documents = tuple(label for label, _ in vectors)
        self.weights: dict[str, Vector] = {label: {} for label in self.labels}

        # Seeded shuffling makes every fit reproducible from the bundled data.
        rng = random.Random(7433)
        for _ in range(7):
            rng.shuffle(vectors)
            for correct, vector in vectors:
                scores = self._predict(vector)
                rival = max((label for label in self.labels if label != correct),
                            key=scores.__getitem__)
                # All documents have unit norm, so the PA-I denominator is 2.
                step = min(1.0, (1 + scores[rival] - scores[correct]) / 2)
                if step > 0:
                    for label, rate in ((correct, step), (rival, -step)):
                        weights = self.weights[label]
                        for key, value in vector.items():
                            weights[key] = weights.get(key, 0.0) + rate * value

    def _vector(self, counts: Counter[str]) -> Vector:
        # Repeated stack frames are weaker evidence than new terms.
        vec = {key: self.idf[key] * (1 + math.log(min(count, 5)))
               for key, count in counts.items() if key in self.idf}
        norm = math.sqrt(sum(value * value for value in vec.values()))
        return {key: value / norm for key, value in vec.items()}

    def _predict(self, vector: Vector) -> dict[str, float]:
        return {
            label: sum(w.get(key, 0.0) * value for key, value in vector.items())
            for label, w in self.weights.items()
        }

    def _classify(self, words: list[str]) -> dict[str, tuple[float, float, float]]:
        vec = self._vector(_counts(words))
        fitted = self._predict(vec)
        similarities = [0.0] * len(self.documents)
        for key, value in vec.items():
            for index, weight in self.neighbors[key]:
                similarities[index] += value * weight
        neighbors = {label: 0.0 for label in self.labels}
        for label, similarity in zip(self.documents, similarities):
            neighbors[label] = max(neighbors[label], similarity)
        # A single recognizable word among many unknowns should not be decisive.
        distinct_known = len({word for word in words if word in self.idf})
        quality = min(1.0, .22 * distinct_known + .34) if distinct_known else 0.0
        return {label: (quality * (.55 * max(0.0, fitted[label]) + .45 * neighbors[label]),
                        neighbors[label], fitted[label]) for label in self.labels}

    def rank(self, text: str) -> list[Match]:
        full = self._classify(tokens(text))
        lines = [(line, tokens(line)) for line in _snippets(text)]
        lines.sort(key=lambda pair: sum(
            self.idf.get(word, 0.0) for word in dict.fromkeys(pair[1])
        ), reverse=True)
        focus = [(line, self._classify(words)) for line, words in lines[:32]]
        result = []
        for label, (score, near, fitted) in full.items():
            if focus:
                line, row = max(focus, key=lambda pair: pair[1][label][0])
                strongest, close, pa = row[label]
                if strongest > score:
                    score = .6 * strongest + .4 * score
                    near = .6 * close + .4 * near
                    fitted = .6 * pa + .4 * fitted
            else:
                line = text.strip()[:220]
            result.append(Match(label, score, line, near, fitted))
        return sorted(result, key=lambda m: m.score, reverse=True)


@lru_cache(maxsize=1)
def model() -> Ranker:
    return Ranker(EXAMPLES)

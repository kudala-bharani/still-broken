"""A small, inspectable pairwise ranker of *properties* within a test family.

A familiar function name can occur on both sides of a contrast. Training on
feature differences cancels shared vocabulary. This model only has veto power.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
from math import exp, sqrt
import re

from ..planner._examples import EXAMPLES
from ..planner._ranker import tokens
from ._pairs import PAIRS

# The margin measures directional similarity. It is not a probability.
LIMIT = -0.095


_API = re.compile(
    r"\b(?:sample_size|index_of|full_path|FloatRange|CliRunner|get_parameter_source|"
    r"is_flag|flag_value|ParamType)\b|--[a-z][\w-]*",
    re.I,
)
_VARIANTS = {
    "biased": "bias",
    "biases": "bias",
    "unbiased": "bias",
    "duplication": "duplicate",
    "repeated": "repeat",
    "repeats": "repeat",
    "frequencies": "frequency",
    "ordering": "order",
    "colored": "color",
    "colour": "color",
    "colors": "color",
    "colours": "color",
    "rounding": "round",
    "rounded": "round",
    "localized": "locale",
    "localised": "locale",
    "slower": "slow",
    "slowest": "slow",
    "slowness": "slow",
}


def _words(text: str) -> list[str]:
    return [_VARIANTS.get(w, w) for w in tokens(_API.sub(" ", text))]


def _terms(text: str) -> list[str]:
    return [s[:6] for s in _words(text)]


def _features(words: list[str]) -> dict[str, float]:
    unigram = dict.fromkeys(words, 1.0)
    bigram = {a + " " + b: 0.55 for a, b in zip(words, words[1:])}
    return unigram | bigram


def _unit(v: dict[str, float]) -> dict[str, float]:
    norm = sqrt(sum(x * x for x in v.values()))
    return {k: v[k] / norm for k in v if v[k]}


def _dot(w: dict[str, float], v: dict[str, float]) -> float:
    return sum(w.get(k, 0.0) * x for k, x in v.items())


@lru_cache(maxsize=len(PAIRS))
def _fit(probe: str) -> dict[str, float]:
    pairs = []
    for yes, no in PAIRS[probe]:
        delta = Counter(_features(_terms(yes)))
        delta.subtract(_features(_terms(no)))
        pairs.append(_unit(dict(delta)))

    # Batch gradient descent on pairwise logistic loss with L2 regularization.
    # No random initialization, stored floats, environment variables or model I/O.
    w: dict[str, float] = {}
    for _ in range(48):
        gradient = {k: 0.04 * x for k, x in w.items()}
        for d in pairs:
            scale = -1 / (len(pairs) * (1 + exp(_dot(w, d))))
            for k, x in d.items():
                gradient[k] = gradient.get(k, 0.0) + x * scale
        w = {k: w.get(k, 0.0) - 2 * g for k, g in gradient.items()}
    return _unit(w)


@dataclass(frozen=True)
class Contrast:
    margin: float
    quote: str
    cues: tuple[str, ...]

    @property
    def objects(self) -> bool:
        return self.margin <= LIMIT


@lru_cache(maxsize=1)
def _frequency() -> Counter:
    return Counter(term for rows in EXAMPLES.values() for t in rows for term in set(_terms(t)))


@lru_cache(maxsize=len(PAIRS))
def _distinctive(probe: str) -> set[str]:
    # A lone word common in successful requests must never veto its own family.
    positive = list(EXAMPLES[probe]) + [yes for yes, _ in PAIRS[probe]]
    familiar = {k for text in positive for k in _features(_terms(text))}
    return {k for k, v in _fit(probe).items() if v < -0.055 and k not in familiar and _frequency()[k] < 5}


def compare(probe: str, text: str) -> Contrast:
    """Locate a dissenting clause. A long trace must not dilute a short objection."""
    w = _fit(probe)
    worst = Contrast(0.0, "", ())
    for line in re.split(r"\n+|(?<=[.!?;])\s+|,?\s+\b(?:but|whereas|yet|although)\s+", text, flags=re.I):
        for start in range(0, len(line), 190):
            part = line[start : start + 220].strip()
            words = _words(part)
            terms = [word[:6] for word in words]
            # Evaluate local windows as well as the line. A strong API match
            # at the beginning can otherwise hide a dissenting final clause.
            anchors = _distinctive(probe)
            windows = {(0, len(words))}
            for i, term in enumerate(terms):
                if term in anchors or " ".join(terms[i : i + 2]) in anchors:
                    windows.add((max(0, i - 2), i + 3))
            for a, b in sorted(windows):
                cues = {k: word for k, word in zip(terms[a:b], words[a:b])}
                cues.update(
                    {
                        terms[i] + " " + terms[i + 1]: words[i] + " " + words[i + 1]
                        for i in range(a, min(b, len(words)) - 1)
                    }
                )
                ranked = sorted((k for k in cues if k in anchors), key=lambda k: w[k])
                if not ranked:
                    continue
                vector = _unit({k: x for k, x in _features(terms[a:b]).items() if k in w})
                margin = _dot(w, vector)
                if margin < worst.margin:
                    worst = Contrast(round(margin, 5), part, tuple(cues[k] for k in ranked[:3]))
    return worst

"""Fixed tests of cross-project transfer. There is no report-specific fitting."""

from __future__ import annotations

from hashlib import sha256
from pathlib import Path
import re

from stillbroken.intake import report_text
from stillbroken.project import Project, build
from stillbroken.retrieval import MODES, _query, _stem, _words, rank

from .location_score import first

ROOT = Path(__file__).resolve().parents[1]
REPO = "pytest-dev/pytest"
VERSION = "8.3.4"
REF = "53f8b4e634c5066c4f797a87b20060edbb086240"
ARCHIVE_DIGEST = "3b12683459a85edca218d6c128ab2299aabd9a0c9fd046a43b7fb86080f0702c"
INDEX_DIGEST = "5bc78e80bec6ce58981a92ab5842e1228a4b675683d147285d54a366d3d94741"
TEST_FILE = re.compile(r"testing/(?:\w+/)*(?:test_\w+|\w+_test)\.py", re.ASCII)
METHODS = ("largest", "filenames", "names", *MODES)


def sources() -> dict[str, str]:
    return {
        name: sha256((ROOT / name).read_bytes()).hexdigest()
        for name in (
            "docs/transfer-plan.md",
            "benchmarks/location_score.py",
            "benchmarks/transfer_score.py",
            "scripts/index_tests.py",
            "stillbroken/intake.py",
            "stillbroken/project.py",
            "stillbroken/retrieval.py",
            "stillbroken/embeddings.py",
            "stillbroken/potion-int8.bin",
        )
    }


class Experiment:
    def __init__(self, project: Project):
        self.index = project.index
        if self.index.ref != INDEX_DIGEST or project.skipped:
            raise ValueError("Unexpected pytest index. Use only the selected 8.3.4 files.")
        self.names = build(
            {"skipped": 0, "tests": [dict(d.test, terms=[], calls=[]) for d in self.index.docs]}
        ).index
        sizes = self.index.sizes
        self.largest = sorted(sizes, key=lambda path: (-sizes[path], path))
        self.parts = {p: {_stem(w) for w in _words(Path(p).stem)} for p in self.largest}

    def predict(self, title: str, body: str) -> dict:
        """Only the two source fields enter this boundary, independently of labels."""
        try:
            report_text({"title": title, "body": body})
        except ValueError:
            return {m: (self.largest[:10] if m == "largest" else []) for m in METHODS}
        head, text = _query(title, body)
        words = {_stem(w) for w in head + text}
        # Stable tie-breaks retain the largest-file order even with no overlap.
        files = sorted(self.largest, key=lambda p: -len(self.parts[p] & words))
        full = rank(self.index, title, body)
        stripped = rank(self.names, title, body)["keyword"]
        return {
            "largest": self.largest[:10],
            "filenames": files[:10],
            "names": [r.test["path"] for r in stripped[:10]],
            **{m: [r.test["path"] for r in full[m][:10]] for m in MODES},
        }


def score(rows: list[dict]) -> dict:
    by_method = {}
    sets = {}
    for method in METHODS:
        ranks = [first(r, method) for r in rows]
        hits = {i for i, n in enumerate(ranks) if n is not None and n <= 3}
        sets[method] = hits
        by_method[method] = {
            "top1": ranks.count(1),
            "top3": len(hits),
            "mrr10": round(sum(1 / r for r in ranks if r) / len(rows), 6) if rows else None,
            "abstained": sum(not r["predictions"][method] for r in rows),
        }
    paired = {}
    for method in METHODS:
        if method != "keyword":
            paired[method] = dict(
                gains=len(sets["keyword"] - sets[method]),
                losses=len(sets[method] - sets["keyword"]),
            )
    return {"n": len(rows), "methods": by_method, "paired": paired}


def summaries(rows: list[dict], sizes: dict[str, int]) -> dict:
    single = [r for r in rows if len(r["paths"]) == 1]
    distinct = {}
    for r in rows:
        distinct.setdefault(r["commit"], r)
    full = score(rows)
    k = full["methods"]["keyword"]["top3"]
    baselines = max(full["methods"][m]["top3"] for m in ("largest", "filenames"))
    return {
        "all": full,
        "reachable": score([r for r in rows if sizes.keys() & set(r["paths"])]),
        "single": score(single),
        "distinct": score(list(distinct.values())),
        "exceeds_baselines": k > baselines,
        "sizes": dict(sorted(sizes.items())),
    }

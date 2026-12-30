"""Score a historical issue-to-test-module retrieval experiment before opening targets."""

from __future__ import annotations

from hashlib import sha256
from pathlib import Path

from stillbroken.retrieval import MODES, index, rank

HISTORICAL = "8.1.8"
METHODS = ("largest", *MODES)
ROOT = Path(__file__).resolve().parents[1]
RAW = "77b11222385898001ebc5a27c8a2e81d84e8fc8f365ef988b56c5a23dfee6f71"


def sources() -> dict[str, str]:
    return {
        key: sha256((ROOT / key).read_bytes()).hexdigest()
        for key in (
            "docs/retrieval-plan.md",
            "benchmarks/location_score.py",
            "stillbroken/retrieval.py",
            "stillbroken/test-index.json",
            "stillbroken/embeddings.py",
            "stillbroken/potion-int8.bin",
        )
    }


def predict(title: str, body: str) -> dict[str, list[str]]:
    """Return ranks 1 through 10. Only title, body and the 8.1.8 index enter the retrievers."""
    idx = index("click", HISTORICAL)
    largest = sorted(idx.sizes, key=lambda v: (-idx.sizes[v], v))
    return {
        "largest": largest[:10],
        **{name: [r.test["path"] for r in hits[:10]] for name, hits in rank(idx, title, body).items()},
    }


def first(row: dict, method: str) -> int | None:
    return next((n for n, path in enumerate(row["predictions"][method], 1) if path in row["paths"]), None)


def summary(rows: list[dict]) -> dict:
    metrics = {}
    for mode in METHODS:
        hits = [first(row, mode) for row in rows]
        metrics[mode] = {
            "top1": hits.count(1),
            "top3": sum(n is not None and n <= 3 for n in hits),
            "mrr10": round(sum(1 / n for n in hits if n) / len(hits), 6) if hits else None,
            "abstained": sum(not row["predictions"][mode] for row in rows),
        }
    paired = {}
    for mode in METHODS[:-1]:
        base = {i for i, r in enumerate(rows) if (first(r, mode) or 11) <= 3}
        hybrid = {i for i, r in enumerate(rows) if (first(r, "hybrid") or 11) <= 3}
        paired[mode] = {"gains": len(hybrid - base), "losses": len(base - hybrid)}
    return {"n": len(rows), "methods": metrics, "paired": paired}


def choose(scores: dict) -> dict:
    values = scores["methods"]
    h, k, b = values["hybrid"], values["keyword"], values["largest"]
    approved = h["top3"] > k["top3"] and h["top1"] >= k["top1"] and h["top3"] > b["top3"]
    mode = "hybrid" if approved else "keyword"
    return {"default": mode, "exploratory": values[mode]["top3"] <= b["top3"]}

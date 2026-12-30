#!/usr/bin/env python3
"""Package the checked Potion model and current test indexes for the offline tour."""

import base64
import json
import math
from pathlib import Path
import sys

if __name__ == "__main__" and not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from stillbroken import embeddings, retrieval  # noqa: E402


def _document_ids(doc: retrieval.Doc, idx: retrieval.Index) -> list[int]:
    # Store token IDs instead of 64 doubles per test. Check the reconstructed
    # phrase against _describe so a change to the source index fails the build.
    test = doc.test
    title = test["name"].replace("::", " ")
    module = test["path"].split("/")[-1].removesuffix(".py")
    words = retrieval._words
    phrase = words(title) * 3 + words(module) + words(" ".join(test["calls"]))[:10]
    text = " ".join(phrase + words(" ".join(test["terms"]))[:8])
    if retrieval._center(embeddings.encode(text), idx.mean) != doc.vector:
        raise ValueError("Review the offline test embedding recipe before rebuilding.")
    return list(embeddings._token_ids(text))


def _snapshot(idx: retrieval.Index) -> dict:
    paths = {path: i for i, path in enumerate(idx.sizes)}
    docs = []
    # Keep posting lists flat. Their triples contain the test index, weighted
    # frequency and original identifier label (empty for two-word features).
    postings = {key: [] for key in sorted(idx.df)}
    for i, doc in enumerate(idx.docs):
        test = doc.test
        docs.append(
            {
                "file": paths[test["path"]],
                "name": test["name"],
                "line": test["line"],
                "end": test["end"],
                "size": doc.size,
                "ids": _document_ids(doc, idx),
            }
        )
        for key, frequency in doc.terms.items():
            postings[key].extend((i, frequency, doc.labels.get(key, "")))

    return {
        "repository": idx.repo,
        "version": idx.version,
        "ref": idx.ref,
        "paths": list(paths),
        "docs": docs,
        "mean": list(idx.mean),
        "avgSize": idx.avg_size,
        "postings": postings,
        # Index by the number of distinct tests containing each term.
        "idf": [0]
        + [
            math.log1p((len(docs) - n + 0.5) / (n + 0.5))
            for n in range(1, max(idx.df.values(), default=0) + 1)
        ],
    }


def export_search() -> dict:
    """Use the same integrity-checked inputs and numeric conventions as retrieval.rank."""
    vocab, pack = embeddings._model()
    return {
        "model": {
            "data": base64.b64encode(pack).decode("ascii"),
            "rows": len(vocab),
            "dimensions": embeddings.DIMENSIONS,
        },
        "stopwords": sorted(retrieval._STOP),
        "inflect": dict(retrieval._INFLECT),
        "tf": [0] + [1 + math.log(n) for n in range(1, 7)],
        "compensatedSum": sum([1e16, 1.0, -1e16]) == 1.0,
        "threshold": retrieval.DENSE_THRESHOLD,
        "snapshots": {
            package: _snapshot(retrieval.index(package, version))
            for package, version in retrieval.CURRENT.items()
        },
    }


if __name__ == "__main__":
    json.dump(export_search(), sys.stdout, separators=(",", ":"), allow_nan=False)
    print()

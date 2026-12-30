#!/usr/bin/env python3
"""Export the fitted local ranker for inference in the offline tour."""

import json
import math
import sys
from pathlib import Path

if __name__ == "__main__" and not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from stillbroken.planner import _ranker  # noqa: E402


def export_ranker() -> dict:
    """Index both sparse matrices by feature so a query touches only matching rows."""
    fitted = _ranker.model()
    labels = list(fitted.labels)
    # Each row holds the IDF and two flat lists of (index, weight) pairs.
    # Classifier indices refer to labels. Neighbor indices refer to documents.
    features = {key: [idf, [], []] for key, idf in fitted.idf.items()}
    for index, label in enumerate(labels):
        for key, weight in fitted.weights[label].items():
            features[key][1].extend((index, weight))
    for key, neighbors in fitted.neighbors.items():
        for index, weight in neighbors:
            features[key][2].extend((index, weight))
    return {
        "version": _ranker.MODEL_VERSION,
        "labels": labels,
        "documents": [labels.index(label) for label in fitted.documents],
        "stopwords": sorted(_ranker._STOPWORDS),
        "inflect": dict(_ranker._INFLECT),
        # Preserve tie breaks across math libraries and Python's change to sum() in 3.12.
        "tf": [1 + math.log(n) for n in range(1, 6)],
        "compensatedSum": sum([1e16, 1.0, -1e16]) == 1.0,
        "features": features,
    }


if __name__ == "__main__":
    json.dump(export_ranker(), sys.stdout, separators=(",", ":"), allow_nan=False)
    print()

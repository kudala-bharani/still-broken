"""Fit and independently recheck a selective reader for the three Click search leaders.

The data retained here are numeric features derived on device. Only the
strongest test per method is eligible. Group all methods of an issue
together during cross-validation and withhold a suggestion below threshold.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
import subprocess

from stillbroken.related import related
from . import coverage_search as source, coverage_run as run
from .coverage_score import require
from .evidence_data import BASE, ROOT, digest, load

TRAIN = BASE / "coverage-ranking-train.json"
MODEL = BASE / "coverage-ranking-model.json"
CODE = ("web/src/pointer.ts", "web/tests/route-features.mjs")
FOLDS = 5
L2 = 2.0


def features(reports, model=None):
    pairs = []
    for r in reports:
        report = {k: r[k].strip() for k in ("title", "body")}
        data = related({"package": "click", "report": report})
        require(data["ref"] == source.PIN.ref and data["default"] == "keyword", "The search suite changed.")
        pairs.append(dict(report=report, results=data["results"]))
    proc = subprocess.run(
        ["node", "--experimental-strip-types", CODE[1]],
        cwd=ROOT,
        input=json.dumps(dict(pairs=pairs, model=model)).encode(),
        check=True,
        capture_output=True,
        timeout=35,
    )
    encoded = json.loads(proc.stdout)
    tests = source.index_source()["tests"]
    ids = {t["path"] + "::" + t["name"]: i for i, t in enumerate(tests)}
    numeric = []
    for pair, row in zip(pairs, encoded["rows"], strict=True):
        first = {m: ids[group[0]["node"]] if group else None for m, group in pair["results"].items()}
        values = {str(ids[c["node"]]): c["values"] for c in row["options"]}
        require(set(map(int, values)) == set(first.values()) - {None}, "Changed feature candidates.")
        numeric.append(dict(first=first, values=values, highlight=ids.get(row["selection"])))
    return encoded["names"], numeric


def training(work):
    path = work / "commands" / "screened.json"
    require(digest(path) == load(source.fifth.LOCK)["screened"]["commands"], "Training input changed.")
    inputs = {r["number"]: r for r in load(path)}
    data = source.check(load(source.RESULTS))
    names, rows = features([inputs[r["number"]] for r in source.selected()])
    for row, expected in zip(rows, data["forecast"]["rows"], strict=True):
        require(row["first"] == expected["first"], "A training leader changed.")
    return dict(
        names=names,
        values=[row["values"] for row in rows],
        study=digest(source.RESULTS),
        features={p: digest(ROOT / p) for p in CODE},
    )


def ratings(data):
    return [
        {k: v for name, items in data["votes"].items() if name.endswith(role) for k, v in items.items()}
        for role in "ab"
    ]


def examples(data):
    study = source.check(load(source.RESULTS))
    require(digest(source.RESULTS) == data["study"], "Input ratings changed.")
    require(data["features"] == {p: digest(ROOT / p) for p in CODE}, "Feature reader changed.")
    tests = source.index_source()["tests"]
    a, b = ratings(study)
    rows = []
    for row, entry, values in zip(
        source.selected(), study["forecast"]["rows"], data["values"], strict=True
    ):
        require(
            set(values) == {str(i) for i in entry["first"].values() if i is not None}, "Wrong test set."
        )
        candidates = []
        for test, x in values.items():
            require(
                len(x) == len(data["names"]) and all(type(n) in (int, float) and -1 <= n <= 1 for n in x),
                "Invalid training row.",
            )
            key = source.mask(row, tests[int(test)])
            grades = {a[key], b[key]}
            candidates.append(
                dict(
                    x=x,
                    y=int(grades <= {"near", "direct"}),
                    direct=int(grades == {"direct"}),
                    test=int(test),
                )
            )
        rows.append(dict(fold=int(row["sha256"], 16) % FOLDS, candidates=candidates, first=entry["first"]))
    return rows


def solve(h, g):
    # Full-rank Newton system from the ridge penalty, with a separate intercept.
    n = len(g)
    for j in range(n):
        pivot = max(range(j, n), key=lambda r: abs(h[r][j]))
        for vec in (h, g):
            vec[j], vec[pivot] = vec[pivot], vec[j]
        d = h[j][j]
        require(abs(d) > 1e-10, "Invalid design matrix.")
        for i in range(j + 1, n):
            k = h[i][j] / d
            g[i] -= k * g[j]
            for col in range(j, n):
                h[i][col] -= k * h[j][col]
    for j in reversed(range(n)):
        g[j] = (g[j] - math.fsum(h[j][i] * g[i] for i in range(j + 1, n))) / h[j][j]
    return g


def fit(rows):
    pairs = [([1.0, *r["x"]], r["y"]) for rec in rows for r in rec["candidates"]]
    n = len(pairs[0][0])
    w = [0.0] * n
    for _ in range(15):
        grad = [L2 * x if i else 0.0 for i, x in enumerate(w)]
        h = [[L2 if i == j and i else 0.0 for i in range(n)] for j in range(n)]
        for x, y in pairs:
            p = 1 / (1 + math.exp(-math.fsum(a * b for a, b in zip(w, x, strict=True))))
            scale = p * (1 - p)
            for i, xi in enumerate(x):
                if xi:
                    grad[i] += (p - y) * xi
                    for j in range(i + 1):
                        h[i][j] += scale * xi * x[j]
        for i in range(n):
            for j in range(i):
                h[j][i] = h[i][j]
        step = solve(h, grad)
        w = [a - b for a, b in zip(w, step, strict=True)]
        if max(map(abs, step)) < 1e-8:
            return dict(bias=round(w[0], 9), weights=[round(v, 9) for v in w[1:]])
    raise ValueError("The relevance model did not converge.")


def score(x, model):
    z = model["bias"] + math.fsum(a * b for a, b in zip(x, model["weights"], strict=True))
    return round(1 / (1 + math.exp(-z)), 6)


def choose(values, model):
    options = [(int(k), score(x, model)) for k, x in values.items()]
    pick, quality = max(options, key=lambda pair: pair[1], default=(None, 0))
    return pick if quality >= model["threshold"] else None


def count(pairs, threshold):
    selected = [row for p, row in pairs if p >= threshold]
    useful = sum(x["y"] for x in selected)
    return dict(
        offered=len(selected),
        useful=useful,
        direct=sum(x["direct"] for x in selected),
        precision=round(useful / len(selected), 4) if selected else None,
    )


def train(data):
    rows = examples(data)
    oof = []
    for k in range(FOLDS):
        model = fit([row for row in rows if row["fold"] != k])
        for row in rows:
            if row["fold"] == k and row["candidates"]:
                oof.append(max(((score(c["x"], model), c) for c in row["candidates"]), key=lambda r: r[0]))
    grid = {f"{i / 100:.2f}": count(oof, i / 100) for i in range(10, 81, 5)}
    # The highest-volume threshold that clears 55% useful inspections in
    # grouped validation. If this training target is unattainable, retain a
    # minimum sample and maximize usefulness with a penalty for bad leads.
    acceptable = [k for k, s in grid.items() if s["offered"] >= 30 and (s["precision"] or 0) >= 0.55]
    options = acceptable or [k for k, s in grid.items() if s["offered"] >= 30]
    require(bool(options), "No usable validation threshold.")

    def benefit(k):
        s = grid[k]
        return s["useful"] * 2.5 - s["offered"]

    key = max(options, key=(lambda k: grid[k]["offered"]) if acceptable else benefit)
    return dict(
        training=run.checksum(data),
        pairs=sum(len(row["candidates"]) for row in rows),
        issues=len(rows),
        names=data["names"],
        ridge=L2,
        folds=FOLDS,
        curve=grid,
        model={**fit(rows), "threshold": float(key)},
    )


def verify():
    result = load(MODEL)
    require(result == train(load(TRAIN)), "Relevance model drift.")
    return result["model"]


def main():
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--extract", type=Path, help="Private work folder for the original training run.")
    parser.add_argument("--fit", action="store_true")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if args.extract:
        run.record(TRAIN, training(args.extract))
    if args.fit:
        run.record(MODEL, train(load(TRAIN)))
    if args.check:
        model = verify()
        print(
            f"Refit Click test ranking from 418 pairs in 188 reports. Threshold {model['threshold']:.2f}."
        )


if __name__ == "__main__":
    main()

"""Offline diagnostic for quoted results. No Python from the reports executes."""

from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import time

from workbench import agent, claim_planner, contract, index, model, paired_planner
from . import control_trial as original
from .outcomes import validate
from .study import HERE, digest, load, write

CONTROL = HERE / "controls/claims"
HOLDOUT = {
    "reports.json": "6ecd418107dad05e4066da99dc3b3df5ebbee98c1036b147d3db17cc2ae20839",
    "reference.json": "6f957fd0a9dcf7fd7109c02a21fcbbe3f0888db914563ddff85679bea14f1421",
}
SAMPLES = (*original.SAMPLES, "unseen")
VERSIONS = ("repo-v8", "repo-v9")


def read(name, sample):
    if sample in original.SAMPLES:
        return original.read(name, sample)
    validate(sample == "unseen" and name in HOLDOUT, "Unknown control input.")
    path = CONTROL / name
    validate(digest(path) == HOLDOUT[name], "Changed unseen control.")
    return load(path)


def inputs(sample):
    examples = read("reports.json", sample)
    ids = [r["id"] for r in examples]
    count = 80 if sample == "unseen" else original.SAMPLES[sample][2]
    validate(
        len(ids) == len(set(ids)) == count and all(set(r) == {"id", "title", "body"} for r in examples),
        "Missing, repeated or unexpected diagnostic report.",
    )
    return examples


def predict(reports, engine):
    counts = Counter()
    source = original.SOURCE
    plan = index._plan("loom", {"loom.py": len(source)}, counts)
    snap = index._snapshot("loom", plan, {"loom.py": source}, counts)
    validate(
        snap.digest == "46e8f75af8f7e7edd8d6da8d2b10faf653c20c16048a4e9fc0d9b53a53d0e5ba",
        "Changed diagnostic stub.",
    )
    for item in reports:
        report = {k: item[k] for k in ("title", "body")}
        start = time.monotonic()
        before = paired_planner.investigate(snap, report, model=engine)
        after = claim_planner.refine(
            before, snap, report, model=engine, deadline=start + agent.MAX_SECONDS
        )
        for result in (before, after):
            p = result["plan"] or {}
            yield {
                "id": item["id"],
                "version": result["version"],
                "call": p.get("call"),
                "expected": contract.format_outcome(p["expected"]) if p.get("expected") else None,
                "calls": result["usage"]["calls"],
                "errors": result["usage"]["errors"],
            }


def scores(rows, sample, mode):
    validate(mode in original.MODES, "Unexpected mode.")
    ids = [r["id"] for r in inputs(sample)]
    gold = read("reference.json", sample)
    positive = 40 if sample == "unseen" else original.SAMPLES[sample][3]
    validate(
        [r["id"] for r in gold] == ids and sum(bool(r["positives"]) for r in gold) == positive,
        "Unexpected label file.",
    )
    validate(
        [(r["id"], r["version"]) for r in rows] == [(k, v) for k in ids for v in VERSIONS],
        "Predictions are missing, duplicate or reordered.",
    )
    if sample != "unseen":
        validate(
            rows[::2] == original.read(mode + ".json", sample)[1::2],
            "Paired planner disagrees with the archived decision.",
        )
    results = {v: Counter() for v in VERSIONS}
    for row, ref in zip(rows, (r for r in gold for _ in VERSIONS), strict=True):
        validate(
            set(row) == {"id", "version", "expected", "call", "calls", "errors"}
            and type(row["calls"]) is int
            and 0 <= row["calls"] <= (4 if mode == "model" else 0)
            and type(row["errors"]) is int
            and row["errors"] == 0
            and (row["call"] is None or type(row["call"]) is str)
            and (row["expected"] is None or row["call"] and type(row["expected"]) is str),
            "Bad prediction or budget.",
        )
        tag = original.classify(ref["positives"], row["call"], row["expected"])
        results[row["version"]][tag] += 1
    return results


def evaluate(sample, mode, *, folder=CONTROL, generate=False, rerun=False):
    path = folder / f"{sample}-{mode}.json"
    if generate or rerun:
        engine = model.LocalModel() if mode == "model" else None
        try:
            new = list(predict(inputs(sample), engine))
        finally:
            if engine:
                engine.close()
        # Finish and preserve predictions before opening the answer key.
        if generate:
            write(path, new)
        validate(load(path) == new, "Diagnostic changed.")
    return scores(load(path), sample, mode)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sample", choices=SAMPLES)
    parser.add_argument("--mode", choices=original.MODES)
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--save", type=Path, help="First write to a new directory, or verify an identical file."
    )
    group.add_argument(
        "--run", action="store_true", help="Regenerate selected decisions and compare them."
    )
    args = parser.parse_args()
    if (args.save or args.run) and not args.mode:
        parser.error("Choose --mode literal or model for local execution.")
    for sample in [args.sample] if args.sample else SAMPLES:
        for mode in [args.mode] if args.mode else original.MODES:
            result = evaluate(
                sample, mode, folder=args.save or CONTROL, generate=bool(args.save), rerun=args.run
            )
            print(sample, mode, json.dumps(result, sort_keys=True), flush=True)


if __name__ == "__main__":
    main()

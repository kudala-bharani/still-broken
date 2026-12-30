"""Rerun all synthetic examples through the application. These are development results."""

from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path

from workbench import index, model
from . import app_trial as app, control_trial as original, editor_trial as previous
from .outcomes import validate
from .study import HERE, load, write

HOME = HERE / "controls/application"


def predict(reports, engine, *, reader=app):
    counts = Counter()
    source = original.SOURCE
    plan = index._plan("loom", {"loom.py": len(source)}, counts)
    snap = index._snapshot("loom", plan, {"loom.py": source}, counts)
    validate(
        snap.digest == "46e8f75af8f7e7edd8d6da8d2b10faf653c20c16048a4e9fc0d9b53a53d0e5ba", "Changed API."
    )
    for item in reports:
        report = {k: item[k] for k in ("title", "body")}
        result = reader.Application.investigate(snap, report, model=engine)
        validate(result["version"] == reader.CURRENT, "Wrong editor.")
        yield dict(
            id=item["id"],
            **previous.label(result["plan"]),
            calls=result["usage"]["calls"],
            errors=result["usage"]["errors"],
        )


def score(sample, mode, rows):
    validate(sample in previous.SAMPLES and mode in original.MODES, "Unexpected evaluation.")
    previous.bind_labels()
    ids = [r["id"] for r in previous.inputs(sample)]
    refs, pairs = previous.reference(sample)
    validate(
        [r["id"] for r in rows] == ids == [r["id"] for r in refs],
        "Missing, repeated or reordered prediction.",
    )
    outcomes = {}
    for item, ref in zip(rows, refs, strict=True):
        validate(
            set(item) == {"id", "call", "expected", "calls", "errors"}
            and type(item["calls"]) is int
            and 0 <= item["calls"] <= (4 if mode == "model" else 0)
            and type(item["errors"]) is int
            and item["errors"] == 0,
            "Prediction error or call budget exceeded.",
        )
        call, result = item["call"], item["expected"]
        validate(
            (call is None or type(call) is str and call)
            and (result is None or call and type(result) is str and result),
            "Invalid prediction.",
        )
        outcomes[item["id"]] = original.classify(ref["positives"], call, result)
    totals = Counter(outcomes.values())
    if pairs:
        totals["both"] = sum(
            outcomes[p["positive"]] == "correct" and outcomes[p["negative"]] == "declined" for p in pairs
        )
    return totals


def run(sample, mode, *, folder=HOME, generate=False, recheck=False, reader=app):
    path = folder / f"{sample}-{mode}.json"
    if generate or recheck:
        engine = model.LocalModel() if mode == "model" else None
        try:
            rows = list(predict(previous.inputs(sample), engine, reader=reader))
        finally:
            if engine:
                engine.close()
        if generate:
            write(path, rows)
        validate(load(path) == rows, "Editor output changed.")
    return score(sample, mode, load(path))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--current",
        action="store_true",
        help="Compare the installed reader with the archived predictions, including model call counts.",
    )
    p.add_argument("--mode", choices=original.MODES)
    p.add_argument("--sample", choices=previous.SAMPLES)
    group = p.add_mutually_exclusive_group()
    group.add_argument("--save", type=Path, help="First write only. Existing data must match exactly.")
    group.add_argument("--run", action="store_true", help="Repeat inference and check the stored outputs.")
    a = p.parse_args()
    if a.current and not a.run:
        p.error("Use --current with --run and --mode.")
    if a.current:
        from . import revision_trial as selected
    else:
        selected = app
    if (a.save or a.run) and not a.mode:
        p.error("Choose --mode literal or model to run the planner.")
    for sample in [a.sample] if a.sample else previous.SAMPLES:
        for mode in [a.mode] if a.mode else original.MODES:
            result = run(
                sample, mode, folder=a.save or HOME, generate=bool(a.save), recheck=a.run, reader=selected
            )
            print(sample, mode, json.dumps(result), flush=True)


if __name__ == "__main__":
    main()

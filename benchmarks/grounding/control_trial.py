"""Score synthetic development controls and their independent replication.

No example code runs. Keep these diagnostic predictions separate from GitHub.

For attribution this diagnostic shares v7's exact output with the v8 pass.
The GitHub trials have separate, independent first attempts and executions.
"""

from __future__ import annotations

import argparse
import ast
from collections import Counter
import json

from stillbroken.intake import report_text
from workbench import contract, evidence_planner as reader, index, model, paired_planner, semantic_planner
from .outcomes import validate
from .study import HERE, digest, load

FILES = HERE / "controls"
PINS = {
    "literal.json": "8e7b16ae2ccf477a05caf1eb9e989e07c8f5dff32e61efb5ff31867d589d1e75",
    "model.json": "45a8ad09d4a806ac82cc7e46e7e10f6f7f6e10ec89e3ba00ad7e09d3f1c647b6",
    "reference.json": "27509d4bdf8e374a5ee6d9c9f78a04d11f747e1bb6dba8a25caa01613244b108",
    "reports.json": "7c634de4e101e7c63972bc7ebe036d63dc56331d6f481a4697625517840bab3b",
}
REPLICATION = {
    "reports.json": "0a1c6e5b60a337cb34023b44d467ffe4c65149abb60f438089367a8d07b99a96",
    "reference.json": "1e249c3baa2a41c602f3f078f4c697fe7cd4da19f2eff8577a881f06f1f199f4",
    "literal.json": "b808ed388565ef46c7aa593e5d9b69a05a8be72dfa0787772029ea9a6be8e15f",
    "model.json": "39a45a5096b30404e78a2593c99e8adbed94133cbccc43d4d2f141c99ef7857a",
}
SAMPLES = {
    "development": (FILES, PINS, 90, 40),
    "replication": (FILES / "replication", REPLICATION, 60, 30),
}
SOURCE = b"""def convert(value, mode='plain'):
    pass
def render(value):
    pass
def encode(value):
    pass
class Box:
    def __init__(self,value):
        pass
    def read(self):
        pass
def items(value, limit=None):
    pass
"""
VERSIONS = ("repo-v7", "repo-v8")
MODES = ("literal", "model")


def read(key, sample="development"):
    root, pins, _, _ = SAMPLES[sample]
    path = root / key
    validate(
        not root.is_symlink() and not path.is_symlink() and digest(path) == pins[key],
        "Modified diagnostic input.",
    )
    return load(path)


def key(call, result):
    """Typed syntax and literals. For example, False must differ from 0."""
    syntax = ast.dump(ast.parse(call, mode="eval"))
    if result.startswith("raises "):
        return syntax, result
    return syntax, repr(ast.literal_eval(result))


def classify(reference, call, result):
    if result is None:
        return "missed" if reference else "declined"
    if not reference:
        return "unsupported"
    try:
        received = key(call, result)
    except (TypeError, SyntaxError, ValueError, OverflowError, RecursionError):
        return "wrong"
    return "correct" if any(received == key(*pair) for pair in reference) else "wrong"


def scores(records, mode, sample="development"):
    validate(mode in MODES, "Choose a registered control.")
    _, _, total, positive = SAMPLES[sample]
    inputs = read("reports.json", sample)
    gold = read("reference.json", sample)
    ids = [r["id"] for r in inputs]
    validate(
        len(ids) == len(set(ids)) == total and all(set(r) == {"id", "title", "body"} for r in inputs),
        "Malformed or repeated control.",
    )
    validate(
        [r["id"] for r in gold] == ids and sum(bool(r["positives"]) for r in gold) == positive,
        "Reference changed.",
    )
    validate(
        [(r["id"], r["version"]) for r in records] == [(i, v) for i in ids for v in VERSIONS],
        "Missing, reordered or repeated predictions.",
    )
    totals = {v: Counter() for v in VERSIONS}
    for item, row in zip((r for r in gold for _ in VERSIONS), records, strict=True):
        validate(
            type(row["calls"]) is int
            and 0 <= row["calls"] <= (4 if mode == "model" else 0)
            and row["errors"] == 0,
            "Unexpected errors or model budget.",
        )
        totals[row["version"]][classify(item["positives"], row["call"], row["expected"])] += 1
    return totals


def predictions(current, engine=None, *, after_review=None):
    counts = Counter()
    src = {"loom.py": SOURCE}
    snap = index._snapshot("loom", index._plan("loom", {"loom.py": len(SOURCE)}, counts), src, counts)
    validate(
        snap.digest == "46e8f75af8f7e7edd8d6da8d2b10faf653c20c16048a4e9fc0d9b53a53d0e5ba", "Changed stub."
    )
    for record in current:
        report = {k: record[k] for k in ("title", "body")}
        old = semantic_planner.investigate(snap, report, model=engine)
        visible = report_text({k: reader._visible(v) for k, v in report.items()})
        revised = paired_planner.refine(old, snap, visible, model=engine)
        # The live setup check was developed after seeing a miss. Always
        # score the frozen drafts first and keep this retrospective result separate.
        if after_review is not None:
            from workbench import state_guard

            after_review.append(state_guard.protect(revised, report)["plan"] is not None)
        for value in (old, revised):
            p = value["plan"] or {}
            expected = contract.format_outcome(p["expected"]) if p.get("expected") else None
            yield dict(
                id=record["id"],
                version=value["version"],
                call=p.get("call"),
                expected=expected,
                calls=value["usage"]["calls"],
                errors=value["usage"]["errors"],
            )


def check(mode, run=False, sample="development"):
    validate(mode in MODES, "Choose a registered control.")
    saved = read(mode + ".json", sample)
    result = scores(saved, mode, sample)
    if run:
        survivors = []
        engine = model.LocalModel() if mode == "model" else None
        try:
            fresh = list(predictions(read("reports.json", sample), engine, after_review=survivors))
        finally:
            if engine:
                engine.close()
        if fresh != saved:
            changed = sorted({r["id"] for r, s in zip(fresh, saved, strict=True) if r != s})
            raise ValueError("Different diagnostic predictions on " + ", ".join(changed))
        amended = list(fresh)
        changes = []
        for i, keep in enumerate(survivors):
            row = fresh[2 * i + 1]
            if not keep and row["call"] is not None:
                changes.append(row["id"])
                amended[2 * i + 1] = dict(row, call=None, expected=None)
        result["retrospective_setup_check"] = {
            "removed": changes,
            "scores": scores(amended, mode, sample)["repo-v8"],
        }
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--run", choices=MODES, help="Repeat predictions locally and compare each decision."
    )
    parser.add_argument("--sample", choices=SAMPLES, help="Choose one of the two independent files.")
    args = parser.parse_args()
    selected = [args.sample] if args.sample else SAMPLES
    print(json.dumps({s: {k: check(k, args.run == k, s) for k in MODES} for s in selected}, indent=2))

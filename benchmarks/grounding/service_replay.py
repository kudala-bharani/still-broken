"""Does the product reproduce the research drafts? Never approve or run a checkout."""

from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path
import time
from unittest.mock import patch

from workbench import contract, editor, jobs, service

from . import app_trial, claim_development, claim_trial
from .outcomes import validate
from .study import HERE, digest, load

ARCHIVE = HERE / "controls/service-replay.json"
PIN = "e662be4dbb5b1c5e509f0e2131798e1ac8c01e3a643275e0a56aa512af070aa9"
GROUPS = ("G", "H", "I", "J")
# Keys refer to the archived decisions we compare against.
ARMS = (claim_trial.NEW, claim_trial.OFF)


def compare(record, reference):
    validate(
        record.keys() >= {"case", "arm", "status"}
        and all(record[k] == reference[k] for k in ("case", "arm", "status")),
        "Different issue, mode or planning status.",
    )
    if reference["status"] == "source_error":
        validate(set(record) == {"case", "arm", "status"}, "Unavailable source was evaluated.")
        return "unavailable"
    validate(
        set(record) == {"case", "arm", "status", "ms", "calls", "errors", "proposal", "artifact", "preview"}
        and record["status"] == "ok"
        and type(record["ms"]) is int
        and record["ms"] >= 0
        and type(record["errors"]) is int
        and record["errors"] == 0
        and type(record["calls"]) is int
        and record["calls"] == reference["turns"]
        and 0 <= record["calls"] <= (4 if record["arm"] == ARMS[0] else 0),
        "Planning error or changed local call count.",
    )
    validate(
        record["proposal"] == reference["proposal"]
        and record["artifact"] == reference["artifact"]
        and record["preview"] is (True if reference["proposal"] else None),
        "The application did not reproduce the recorded check.",
    )
    return "test" if record["artifact"] else "call" if record["proposal"] else "declined"


def audit():
    validate(digest(ARCHIVE) == PIN, "Application replay changed.")
    data = load(ARCHIVE)
    sources = {g: HERE / "claims" / g / "records.json" for g in GROUPS}
    validate(
        data["version"] == app_trial.CURRENT
        and data["groups"] == {k: digest(p) for k, p in sources.items()},
        "Wrong application or archived predictions.",
    )
    references = {(r["case"], r["arm"]): r for p in sources.values() for r in load(p) if r["arm"] in ARMS}
    totals = {arm: Counter() for arm in ARMS}
    for row in data["rows"]:
        key = row["case"], row["arm"]
        validate(key in references, "Unexpected or repeated application attempt.")
        totals[key[1]][compare(row, references.pop(key))] += 1
    validate(not references, "Missing application attempts.")
    return totals


def finish(app, job):
    end = time.monotonic() + 105
    while time.monotonic() < end:
        row = app.dispatch({"op": "job", "id": job["id"]})
        if row["state"] not in jobs.ACTIVE:
            validate(row["state"] == "done", "Service planning failed.")
            return row["result"]
        time.sleep(0.05)
    raise TimeoutError("Service planning timed out.")


def exercise(parent, snapshot, report, key, arm):
    """Use the same job queue and preview as the UI. Never supply a second revision."""
    project = service.Project(snapshot, None, False, key, "Before", None)
    app = service.Service(project, _session=(parent, key + arm))
    try:
        start = time.monotonic()
        job = app.dispatch(dict(op="investigate", report=report, use_model=arm == ARMS[0]))
        result = finish(app, job)
        validate(result["version"] == service.guide.PLANNER_VERSION, "Different application reader.")
        usage = result["usage"]
        record = dict(
            case=key,
            arm=arm,
            status="ok",
            ms=round((time.monotonic() - start) * 1000),
            calls=usage["calls"],
            errors=usage["errors"],
            proposal=None,
            artifact=None,
            preview=None,
        )
        if plan := result["plan"]:
            draft = result["draft"]
            answer = contract.format_outcome(plan["expected"]) if plan["expected"] else None
            check = app.dispatch(dict(op="prepare", **{k: draft[k] for k in ("call", "kind", "literal")}))
            record.update(
                proposal=contract.fingerprint([key, plan["call"], answer])[:16],
                artifact=draft["test"]["sha256"] if draft["test"] else None,
                preview=(
                    check["call"] == plan["call"]
                    and check["test"] == draft["test"]
                    and contract.wire(check["expected"]) == contract.wire(plan["expected"])
                ),
            )
        return record
    finally:
        app.close()


def regenerate(group, sample, decisions, lock, reference, trees, previous):
    audit()
    trial = claim_development.Development(group, sample, decisions, lock, reference, trees, previous)
    reports = trial.reports()
    original = {
        (r["case"], r["arm"]): r for r in load(HERE / "claims" / group / "records.json") if r["arm"] in ARMS
    }
    parent = service.Service(service.open_project())
    try:
        validate(parent.model is not None, "Install the local model before regenerating.")
        for i, row in enumerate(trial.rows):
            key = row["case"]
            snapshot = None
            for arm in reversed(ARMS) if i % 2 else ARMS:
                ref = original.pop((key, arm))
                validate(digest(trial.decision(key, arm)) == ref["decision"], "Different prediction.")
                if ref["status"] == "source_error":
                    print(key, arm, "unavailable")
                    continue
                if snapshot is None:
                    snapshot = trial.snapshot(row)
                outcome = exercise(parent, snapshot, reports[key], key, arm)
                print(key, arm, compare(outcome, ref), flush=True)
        validate(not original, "Incomplete replay.")
    finally:
        parent.close()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--run",
        choices=GROUPS,
        help="Repeat application planning using the private local inputs for one known group.",
    )
    p.add_argument(
        "--current",
        action="store_true",
        help="Compare the current lab reader to the same archived proposals.",
    )
    names = ("sample", "decisions", "lock", "reference", "trees", "previous")
    for name in names:
        p.add_argument("--" + name, type=Path)
    args = p.parse_args()
    paths = [getattr(args, k) for k in names]
    if args.run:
        if not all(paths):
            p.error(
                "Regeneration needs the original sample, v9 decisions and lock, v8 reference, base trees and v7 archive."
            )
        reader = service.guide if args.current else editor
        with patch.object(service, "guide", reader):
            regenerate(args.run, *paths)
    elif any(paths) or args.current:
        p.error("Specify --run GROUP to regenerate.")
    else:
        for arm, counts in audit().items():
            print("Compared with", arm, dict(counts))


if __name__ == "__main__":
    main()

"""Prospective final-check diagnostic. The locked GitHub comparison stays unchanged."""

from __future__ import annotations

import argparse
from collections import Counter
from copy import deepcopy
import json
from pathlib import Path
import platform

from workbench import answer_review, claim_planner, contract, index, model, report_pointer
from . import claim_controls as controls, claim_trial as claims, control_trial as original, study
from .outcomes import scope, success, validate
from .study import HERE, ROOT, digest, load, now, write

HOME = HERE / "editor"
CHALLENGE = HOME / "confirmation"
LOCK = HOME / "lock.json"
LABELS = HOME / "labels.json"
NEW = "confirmation"
SAMPLES = (*controls.SAMPLES, NEW)
ARMS = (claims.NEW, claims.OFF)
SOURCES = (
    "docs/editor-trial-plan.md",
    "benchmarks/grounding/editor_trial.py",
    "workbench/answer_review.py",
    "workbench/assertion_flow.py",
    "workbench/assertion_flow_worker.py",
    "workbench/report_pointer.py",
)
ORIGINAL = {
    "reports.json": "361bc0f47a8b612600fd17f44c236d6e51e040e0a2bef37acc4f7526142685ed",
    "reference.json": "feaa524603d43a359234d94f3a0e56c42748b79fe129afbea3975c44b8314cb1",
    "pairs.json": "ffb574e5860fb08c6336b7bee60640b3e73bd0135bc79262bc24659c34faded1",
    "notes.md": "3d1afcb6c5bba6677c6c162c01547ce32301543b07bcae76b0e6d94162173f3f",
    "manifest.json": "cba6be034aa3710fe3b47b63b1cf932be1ccc50ee0f5562e61c6122206664678",
}


def policy():
    baseline = claims.policy()
    return dict(
        baseline,
        sources={**baseline["sources"], **{s: digest(ROOT / s) for s in SOURCES}},
        controls={
            p.name: digest(p)
            for name in controls.SAMPLES
            for mode in original.MODES
            for p in (controls.CONTROL / f"{name}-{mode}.json",)
        },
        editor=answer_review.PLANNER_VERSION,
        citations=False,
        synthetic=dict(reports=60, pairs=30),
    )


def locked(*, create=False):
    if create and not LOCK.exists():
        write(LOCK, dict(sealed_at=now(), python=platform.python_version(), policy=policy()))
    value = load(LOCK)
    validate(value["policy"] == policy(), "The locked editor, comparison or scoring code changed.")
    return value


def bind_labels(*, create=False):
    locked()
    pins = {name: digest(CHALLENGE / name) for name in ORIGINAL}
    validate(pins == ORIGINAL, "The original questions or labels changed.")
    pins["validation.json"] = digest(CHALLENGE / "validation.json")
    if (CHALLENGE / "reference-validated.json").exists():
        for name in ("reference-validated.json", "consensus.json"):
            pins[name] = digest(CHALLENGE / name)
    if create and not LABELS.exists():
        write(LABELS, dict(sealed_at=now(), lock=digest(LOCK), sha256=pins))
    seal = load(LABELS)
    validate(
        seal["lock"] == digest(LOCK) and pins == seal["sha256"], "Control labels or validation changed."
    )


def inputs(sample):
    if sample != NEW:
        return controls.inputs(sample)
    reports = load(CHALLENGE / "reports.json")
    ids = [r["id"] for r in reports]
    validate(
        len(ids) == len(set(ids)) == 60 and all(set(r) == {"id", "title", "body"} for r in reports),
        "Unexpected confirmation sample.",
    )
    return reports


def reference(sample):
    if sample != NEW:
        return controls.read("reference.json", sample), []
    pins = load(LABELS)["sha256"]
    labels = "reference-validated.json" if "reference-validated.json" in pins else "reference.json"
    refs = load(CHALLENGE / labels)
    pairs = load(CHALLENGE / "pairs.json")
    sides = {key: {p[key] for p in pairs} for key in ("positive", "negative")}
    validate(
        len(pairs) == 30
        and all(len(v) == 30 for v in sides.values())
        and not sides["positive"] & sides["negative"]
        and {r["id"] for r in refs if r["positives"]} == sides["positive"]
        and {r["id"] for r in refs if not r["positives"]} == sides["negative"],
        "Invalid matched pairs.",
    )
    return refs, pairs


def label(plan):
    plan = plan or {}
    return dict(
        call=plan.get("call"),
        expected=contract.format_outcome(plan["expected"]) if plan.get("expected") else None,
    )


def check(before, after):
    """Only removal is allowed. Capture lost calls even where the answer was already blank."""
    validate(set(before) == set(after) == {"call", "expected"}, "Unexpected prediction fields.")
    for item in (before, after):
        call, answer = item["call"], item["expected"]
        validate(
            (call is None or type(call) is str and call)
            and (answer is None or call and type(answer) is str and answer),
            "Invalid call or answer.",
        )
    if before == after:
        return "unchanged"
    validate(before["call"], "The editor promoted an abstention.")
    validate(
        after["expected"] is None and after["call"] in (before["call"], None),
        "The editor substituted a new test.",
    )
    return "blank" if after["call"] else "dropped"


def screen(trace, report):
    live = answer_review.protect(deepcopy(trace), report)
    report_pointer.attach(live, report, engine=None, enabled=False)
    before = label(trace["plan"])
    after = label(live["plan"])
    return before, after, check(before, after)


def predict(reports, engine):
    counts = Counter()
    source = original.SOURCE
    plan = index._plan("loom", {"loom.py": len(source)}, counts)
    snap = index._snapshot("loom", plan, {"loom.py": source}, counts)
    validate(
        snap.digest == "46e8f75af8f7e7edd8d6da8d2b10faf653c20c16048a4e9fc0d9b53a53d0e5ba",
        "Changed diagnostic API.",
    )
    for item in reports:
        report = {k: item[k] for k in ("title", "body")}
        raw = claim_planner.investigate(snap, report, model=engine)
        before, after, _ = screen(raw, report)
        yield dict(
            id=item["id"],
            before=before,
            after=after,
            calls=raw["usage"]["calls"],
            errors=raw["usage"]["errors"],
        )


def scores(rows, sample, mode):
    validate(mode in original.MODES and sample in SAMPLES, "Unexpected run.")
    reports = inputs(sample)
    ids = [r["id"] for r in reports]
    refs, pairs = reference(sample)
    validate(
        [r["id"] for r in refs] == ids == [r["id"] for r in rows], "Missing or reordered comparison."
    )
    if sample != NEW:
        comparison = [
            dict(id=r["id"], version=claims.NEW, **r["before"], calls=r["calls"], errors=r["errors"])
            for r in rows
        ]
        validate(
            comparison == load(controls.CONTROL / f"{sample}-{mode}.json")[1::2],
            "Drift from stored v9 decisions.",
        )
    output = {side: {} for side in ("before", "after")}
    for row, ref in zip(rows, refs, strict=True):
        check(row["before"], row["after"])
        validate(
            set(row) == {"id", "calls", "errors", "before", "after"}
            and type(row["calls"]) is int
            and 0 <= row["calls"] <= (4 if mode == "model" else 0)
            and type(row["errors"]) is int
            and row["errors"] == 0,
            "Wrong model budget or prediction error.",
        )
        for side, table in output.items():
            pred = row[side]
            table[row["id"]] = original.classify(ref["positives"], pred["call"], pred["expected"])
    totals = {side: Counter(table.values()) for side, table in output.items()}
    if pairs:
        for side, table in output.items():
            totals[side]["both"] = sum(
                table[p["positive"]] == "correct" and table[p["negative"]] == "declined" for p in pairs
            )
    return totals


def controls_run(sample, mode, *, generate=False):
    bind_labels()
    path = HOME / f"{sample}-{mode}.json"
    if generate:
        validate(
            platform.python_version() == locked()["python"], "Use the exact Python version for inference."
        )
        engine = model.LocalModel() if mode == "model" else None
        try:
            write(path, list(predict(inputs(sample), engine)))
        finally:
            if engine:
                engine.close()
    return scores(load(path), sample, mode)


def github(group, sample, decisions):
    """Filter only saved first attempts. Requires neither reviewers nor comparison sources."""
    lock = locked()
    validate(
        group in claims.GROUPS and platform.python_version() == lock["python"], "Wrong group or Python."
    )
    pins = load(decisions / "decisions.json")["sha256"]

    def read(name):
        path = decisions / name
        validate(pins[name] == digest(path), "Decision changed.")
        return load(path)

    data = read("inputs.json")
    validate(digest(sample / "freeze.json") == data["sample"], "Wrong report archive.")
    reports = load(sample / "private/runtime.json")
    study.sampling.compare(data["rows"], reports)
    lookup = {(r["repo"], r["number"]): dict(title=r["title"], body=r["body"] or "") for r in reports}
    rows = []
    for case in data["rows"]:
        report = lookup[case["repo"], case["number"]]
        key = case["case"]
        for arm in ARMS:
            filename = f"decisions/{key}-{arm}.json"
            raw = read(filename)
            validate(
                raw["arm"] == arm and raw["case"] == key and key.startswith(group), "Wrong decision."
            )
            trace = raw["trace"]
            plan = (trace or {}).get("plan") or {}
            status = screen(trace, report)[2] if trace else "unchanged"
            rows.append(
                dict(
                    case=key,
                    arm=arm,
                    decision=pins[filename],
                    call=bool(plan),
                    scope=scope(plan.get("call"), plan.get("expected")),
                    change=status,
                )
            )
    path = HOME / f"{group}.json"
    if not path.exists():
        write(path, dict(sealed_at=now(), lock=digest(LOCK), rows=rows))
    data = load(path)
    validate(data["rows"] == rows and data["lock"] == digest(LOCK), "Changed editor decisions.")
    return Counter(r["change"] for r in rows)


def retained(rows, records):
    selected = [r for r in records if r["arm"] in ARMS]
    validate(len(rows) == len(selected) > 0, "Missing GitHub decisions.")
    totals = {arm: Counter() for arm in ARMS}
    for row, raw in zip(rows, selected, strict=True):
        validate(
            set(row) == {"case", "arm", "decision", "call", "scope", "change"}
            and all(row[key] == raw[key] for key in ("case", "arm", "decision", "scope"))
            and row["call"] is (raw["proposal"] is not None),
            "Editor decision mismatch.",
        )
        change = row["change"]
        validate(
            change == "unchanged"
            or row["call"]
            and (change == "dropped" or change == "blank" and row["scope"] != "open"),
            "Impossible editor change.",
        )
        total = totals[row["arm"]]
        total[change] += 1
        total["original"] += int(success(raw))
        total["retained"] += int(change == "unchanged" and success(raw))
    return totals


def audit(group):
    data = load(HOME / f"{group}.json")
    validate(data["lock"] == digest(LOCK), "Editor changed after freeze.")
    return retained(data["rows"], load(HERE / f"claims/{group}/records.json"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "stage", nargs="?", default="audit", choices=["lock", "labels", "controls", "github", "audit"]
    )
    parser.add_argument("--sample", type=Path)
    parser.add_argument("--decisions", type=Path)
    parser.add_argument("--group", choices=claims.GROUPS, action="append")
    parser.add_argument("--controls", choices=SAMPLES, action="append")
    parser.add_argument("--mode", choices=original.MODES, action="append")
    args = parser.parse_args()
    if args.stage == "lock":
        print(locked(create=True)["sealed_at"], digest(LOCK))
        return
    if args.stage == "labels":
        bind_labels(create=True)
        reference(NEW)
        print(digest(LABELS))
        return
    groups = args.group or claims.GROUPS
    if args.stage == "github":
        if len(groups) != 1 or not (args.sample and args.decisions):
            parser.error("Supply one --group, --sample and --decisions.")
        print(json.dumps(github(groups[0], args.sample, args.decisions)))
        return
    if args.stage == "audit":
        locked()
        for group in groups:
            print(group, json.dumps(audit(group)))
    for sample in args.controls or SAMPLES:
        for mode in args.mode or original.MODES:
            print(
                sample,
                mode,
                json.dumps(controls_run(sample, mode, generate=args.stage == "controls")),
                flush=True,
            )


if __name__ == "__main__":
    main()

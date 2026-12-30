"""Measure the frozen fifth reader on 2026 issues in other repositories."""

from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path
import platform
import re

from . import coverage as audit, coverage_expansion as study, coverage_replication as fifth
from . import coverage_run as run, public_sources
from .coverage_labels import release_labels
from .coverage_score import ARMS, require
from .evidence_data import BASE, ROOT, digest, load, now
from .public_sources import identity

STAGE = "consumers"
LOCK, RESULTS = run.lock_path(STAGE), run.result_path(STAGE)
MARKERS = {
    "click": ("import", "click"),
    "jsonpath-ng": ("from", "jsonpath_ng"),
    "pydash": ("import", "pydash"),
    "markdown": ("import", "markdown"),
    "python-dateutil": ("from", "dateutil"),
}
UPSTREAM = set(fifth.REPOS.values()) | set(audit.REPOSITORIES)
PRIOR = {"groups": {}}
EXCLUDED = "c22c1d8b37a4bb73a043068e5d4406b30f543e6df0d73cfd80f32b4c3d3517ae"
PROTOCOL = "da4826ebae0eabddf7d4c97ba12aa2cccfb43419ea79fe518a043a665c30bf9c"


def sample(name):
    return audit.sample_file(STAGE, name)


def fingerprint(work):
    # Bind this new analysis to the exact source tree that made predictions
    # in the replication, without requiring access to its scores or grades.
    fifth.verify()
    earlier = load(fifth.LOCK)
    require(earlier["runtime"] == platform.python_version(), "Use the replication interpreter.")
    sources = dict(earlier["files"])
    for name in (
        "benchmarks/coverage-replication-lock.json",
        "benchmarks/coverage_consumers.py",
        "docs/coverage-consumers-plan.md",
    ):
        # Keep the pre-measurement collector available for byte-level audit.
        original = BASE / "archive" / "coverage-consumers" / name
        sources[name] = digest(original if original.is_file() else ROOT / name)
    require(sources["docs/coverage-consumers-plan.md"] == PROTOCOL, "Sampling plan changed.")
    require(digest(work / "consumers-exclusions.json") == EXCLUDED, "Wrong exclusion pool.")
    source = work / STAGE
    freeze = load(source / "freeze.json")
    hashes = {**freeze["sha256"], "freeze.json": digest(source / "freeze.json")}
    for name, value in hashes.items():
        require(digest(source / name) == value, "Private input drifted.")
        if name not in ("issues.json", "sources.json"):
            require(digest(sample(name)) == value, "Public method metadata changed.")
    inputs = load(source / "screened.json")
    counts = Counter(x["marker"] for x in inputs)
    return {
        "files": sources,
        "runtime": platform.python_version(),
        "inputs": {STAGE: hashes},
        "screened": {STAGE: digest(source / "screened.json")},
        "triage": {STAGE: digest(sample("triage.json"))},
        "count": {k: counts[k] for k in MARKERS},
        "ordered_inputs": run.checksum(
            [[*identity(x), x["created_at"], x["sha256"], x["marker"], x["skip"]] for x in inputs]
        ),
    }


def verify(work=None):
    run.verify_sources(STAGE)
    lock = load(LOCK)
    require(all(lock["files"][k] == v for k, v in load(fifth.LOCK)["files"].items()), "Reader changed.")
    require(digest(ROOT / "docs/coverage-consumers-plan.md") == PROTOCOL, "Plan changed.")
    if work is not None:
        require(fingerprint(work) == {k: v for k, v in lock.items() if k != "frozen"}, "Input set changed.")
    return lock


def inputs(work, lock):
    size = sum(lock["count"].values())
    pairs = study._items(work, STAGE, {STAGE: size})
    raw = load(work / STAGE / "screened.json")
    for (row, report), original in zip(pairs, raw, strict=True):
        word, module = MARKERS[original["marker"]]
        require(identity(row) == identity(original), "Sample order changed.")
        if report:
            require(
                re.search(
                    rf"(?m)^[ \t]*(?:(?:>>>|\.\.\.:?|In[ \t]*\[\d*\]:)[ \t]*)?{word}[ \t]+{module}\b",
                    report["body"],
                ),
                "Marker missing from the source.",
            )
    return pairs, raw


def predict(work):
    lock = verify(work)
    folder = work / "review-consumers"
    folder.mkdir(exist_ok=False)
    pairs, raw = inputs(work, lock)
    started = now()
    packet = {}
    original = {}
    groups = {k: [] for k in MARKERS}
    rows = run.measure(pairs, original)
    for row, source in zip(rows, raw, strict=True):
        for arm in ARMS:
            if arm in row:
                study._propose(row, row[arm], original, packet)
        groups[source["marker"]].append(row)
    verify(work)
    run.record(
        folder / "fit.json",
        {k: {a: b for a, b in packet[k].items() if a != "outcomes"} for k in sorted(packet)},
    )
    run.record(folder / "outputs.json", {k: packet[k]["outcomes"] for k in sorted(packet)})
    run.record(
        folder / "predictions.json", dict(started=started, finished=now(), groups=groups, lock=digest(LOCK))
    )
    run.record(
        folder / "predictions-lock.json",
        {name: digest(folder / name) for name in ("fit.json", "outputs.json", "predictions.json")},
    )
    print(f"Sealed {len(packet)} masked checks from {len(rows)} 2026 reports.")


def verify_report(data):
    lock = verify()
    require(data["lock"] == digest(LOCK), "Wrong source manifest.")
    require(tuple(data["groups"]) == tuple(data["scores"]) == tuple(MARKERS), "A sample changed.")
    times = [
        audit.stamp(t)
        for t in (
            load(fifth.LOCK)["frozen"],
            lock["frozen"],
            data["started"],
            data["finished"],
            data["scored"],
        )
    ]
    require(times == sorted(times), "Invalid chronology.")
    rows = [row for group in data["groups"].values() for row in group]
    labels = audit.check_sample(STAGE, rows, lock, additional_review=True)
    # The frozen intake encoded an ordinary row as null. The runner
    # normalizes the flag to a bool. Restore the exact original encoding
    # for this digest only. The grade and screening checks still use bool.
    actual = [
        [*identity(row), row["created_at"], row["sha256"], marker, True if row["skip"] else None]
        for marker, group in data["groups"].items()
        for row in group
    ]
    require(run.checksum(actual) == lock["ordered_inputs"], "Ordered inputs changed.")
    require(
        all(r["skip"] == (label["category"] == "withheld") for r, label in zip(rows, labels, strict=True)),
        "Screening changed.",
    )
    excluded = load(BASE / "coverage-replication-exclusions.json")
    require(
        digest(BASE / "coverage-replication-exclusions.json") == EXCLUDED, "Earlier exclusions changed."
    )
    known = set(excluded["digests"])
    seen = set()
    keys = set()
    for marker, group in data["groups"].items():
        require(len(group) == lock["count"][marker] and len(group) <= 25, "Changed quota.")
        counts = Counter()
        order = []
        for row in group:
            name, number = key = identity(row)
            require(name not in UPSTREAM and name and key not in seen, "Not a distinct downstream issue.")
            require(
                number not in excluded["issues"].get(name, ()) and row["sha256"] not in known,
                "Overlap with earlier inputs.",
            )
            counts[name] += 1
            require(counts[name] <= 2, "Repository cap exceeded.")
            created = audit.stamp(row["created_at"])
            require(created.year == 2026, "Prior year in recent collection.")
            order.append((-created.timestamp(), -number, name))
            seen.add(key)
            known.add(row["sha256"])
            audit.validate_row(row, keys, expanded=True)
        require(order == sorted(order), "Creation order changed.")
        require(
            data["scores"][marker] == study.report(group, marker, PRIOR, MARKERS),
            "Aggregate scores changed.",
        )
    return study._packets(data, PRIOR)


def check(*, report=False):
    data = load(RESULTS)
    with release_labels():
        n, m = verify_report(data)
    print(
        f"Verified {sum(map(len, data['groups'].values()))} downstream reports, {n} checks, {m} symptom reviews."
    )
    if report:
        for name, group in data["groups"].items():
            s = data["scores"][name]["revised"]
            e = s["example"]
            print(
                name,
                "n",
                len(group),
                "repos",
                len({identity(r)[0] for r in group}),
                "proposals",
                e["presented"],
                "curated",
                s["original"],
                "matched",
                s["combined"],
                "symptoms",
                s["symptom_observed"],
                "on named",
                e["symptom_on_affected"],
                "failed",
                e["failed"],
                "upgrades",
                s["upgrade_actions"],
            )
    return data


def replay(data, issue):
    repo, sep, number = issue.lower().partition("#")
    require(sep and number.isdecimal(), "Use owner/project#123.")
    target = repo, int(number)
    saved = next((r for group in data["groups"].values() for r in group if identity(r) == target), None)
    require(saved and not saved["skip"], "Unknown or withheld issue.")
    require(platform.python_version() == load(LOCK)["runtime"], "Use the original Python version.")
    report = public_sources.fetch([saved])[target]
    payload = {k: saved[k] for k in audit.FIELDS}
    payload.update(baseline=None, upgrade=None)
    (actual,) = run.measure([(payload, report)], {})
    for arm in ARMS:
        if arm in actual:
            actual[arm]["key"] = study.key(actual, actual[arm])
    require(
        actual == {k: audit._without_review(v) if k in ARMS else v for k, v in saved.items()},
        "Replayed values or versions differ.",
    )
    print(f"Replayed {issue} from identical public input with matching observations.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", nargs="?", choices=("freeze", "predict", "outcomes", "score"))
    parser.add_argument("work", nargs="?", type=Path)
    flags = parser.add_mutually_exclusive_group()
    flags.add_argument("--check", action="store_true")
    flags.add_argument("--report", action="store_true")
    flags.add_argument("--replay", metavar="OWNER/PROJECT#NUMBER")
    args = parser.parse_args()
    if args.check or args.report or args.replay:
        data = check(report=args.report)
        if args.replay:
            replay(data, args.replay)
    elif not args.work or not args.action:
        parser.error("Choose --check, --report or a measurement phase and private work folder.")
    elif args.action == "freeze":
        source = fingerprint(args.work)
        inputs(args.work, source)
        run.record(LOCK, {"frozen": now(), **source})
    elif args.action == "predict":
        predict(args.work)
    else:
        verify(args.work)
        folder = args.work / "review-consumers"
        # Use the same release-label grammar as the fifth reader, including
        # post releases, when decoding a packet as when verifying its scores.
        with release_labels():
            if args.action == "outcomes":
                study.expose_observations(folder)
            else:
                data = study.graded(folder, PRIOR, MARKERS)
                verify_report(data)
                run.record(RESULTS, data)


if __name__ == "__main__":
    main()

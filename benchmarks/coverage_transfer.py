"""Predeclared final comparison on unseen issues, with all three earlier reads retained."""

from __future__ import annotations

import argparse
from pathlib import Path

from . import coverage as audit, coverage_expansion as study, coverage_run as run
from .coverage_labels import release_labels
from .coverage_score import require
from .evidence_data import BASE, digest, load, now
from .public_sources import identity

STAGE = "transfer"
LOCK = run.lock_path(STAGE)
RESULTS = run.result_path(STAGE)
NEW = {"archive": 150, "render": 120, "dates": 120}
GROUPS = {**study.GROUPS, **NEW}
REPOS = {"archive": "pallets/click", "render": "python-markdown/markdown", "dates": "dateutil/dateutil"}
FILES = (
    *study.FILES,
    "benchmarks/coverage-expansion-lock.json",
    "benchmarks/coverage-expansion.json",
    "benchmarks/coverage-expansion-exclusions.json",
    "benchmarks/coverage_transfer.py",
    "docs/coverage-transfer-plan.md",
)


def fingerprint(work):
    return study.fingerprint(work, names=FILES, groups=GROUPS, fresh=NEW, prior=study.STAGE)


def freeze(work):
    study.check()
    inputs = fingerprint(work)
    run.record(LOCK, {"frozen": now(), **inputs})


def verify(work=None):
    run.verify_sources(STAGE)
    lock = load(LOCK)
    if work is not None:
        require(
            fingerprint(work) == {k: v for k, v in lock.items() if k != "frozen"}, "Sealed input changed."
        )
    return lock


def predict(work):
    study.collect(work, study.check(), GROUPS, NEW, STAGE, study.STAGE, verify)


def outcomes(work):
    verify(work)
    study.expose_observations(work / "review-transfer")


def finish(work):
    prior = study.check()
    verify(work)
    data = study.graded(work / "review-transfer", prior, NEW)
    verify_report(data, prior)
    run.record(RESULTS, data)


def validate_sample(name, rows, lock, excluded):
    labels = audit.check_sample(name, [study.select(row) for row in rows], lock, additional_review=True)
    seen = set(excluded["digests"])
    repo = REPOS[name]
    earlier = set(excluded["issues"].get(repo, []))
    ordering = []
    for row, label in zip(rows, labels, strict=True):
        owner, number = identity(row)
        require(owner == repo and number not in earlier, "Unknown repository or previously used identity.")
        require(row["sha256"] not in seen, "Reused issue text.")
        require(row["skip"] == (label["category"] == "withheld"), "Screened text was restored.")
        ordering.append((audit.stamp(row["created_at"]), number))
    require(ordering == sorted(ordering, reverse=True), "Chronological sample order changed.")
    if name == "archive":
        for year in range(2014, 2024):
            require(sum(t.year == year for t, _ in ordering) == 15, "Click annual quota changed.")


def verify_report(data, prior):
    lock = verify()
    require(data["lock"] == digest(LOCK), "Wrong fourth study source manifest.")
    times = [
        audit.stamp(time)
        for time in (prior["scored"], lock["frozen"], data["started"], data["finished"], data["scored"])
    ]
    require(times == sorted(times), "Study chronology changed.")
    require(tuple(data["groups"]) == tuple(GROUPS) == tuple(data["scores"]), "Sample list changed.")
    forbidden = load(BASE / "coverage-expansion-exclusions.json")
    identities, digests = set(), set()
    for name, rows in data["groups"].items():
        require(len(rows) == GROUPS[name], "Changed denominator.")
        if name in NEW:
            validate_sample(name, rows, lock, forbidden)
        else:
            for row, before in zip(rows, prior["groups"][name], strict=True):
                require("previous" not in row, "Unexpected duplicate prior check.")
                require(
                    all(row.get(k) == before.get(k) for k in audit.FIELDS | {"fixed"}),
                    "Original action or identity changed.",
                )
                if (
                    "example" in before
                    and "example" in row
                    and study._same(row["example"], before["example"])
                ):
                    require(row["example"] == before["example"], "An identical earlier case was regraded.")
        for row in rows:
            require(
                identity(row) not in identities and row["sha256"] not in digests,
                "Duplicate identity or input.",
            )
            identities.add(identity(row))
            digests.add(row["sha256"])
            audit.validate_row(study.select(row), set(), expanded=True)
            if name in NEW:
                audit.validate_row(study.select(row, "previous"), set(), expanded=True)
                require(
                    row.get("previous", {}).get("package") != "python-dateutil",
                    "Earlier workflow used a new package.",
                )
        require(
            study.report(rows, name, prior, NEW) == data["scores"][name],
            "Reconstructed paired score changed.",
        )
    return study._packets(data, prior)


def check():
    prior = study.check()
    data = load(RESULTS)
    with release_labels():
        n, m = verify_report(data, prior)
    print(
        f"Checked {sum(GROUPS.values())} distinct reports, {n} new masked proposals and {m} symptom reviews."
    )
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", nargs="?", choices=("freeze", "predict", "outcomes", "score"))
    parser.add_argument("work", nargs="?", type=Path)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if args.check:
        return check()
    if not args.action or not args.work:
        parser.error("Choose an action and a private working directory or --check.")
    with release_labels():
        {"freeze": freeze, "predict": predict, "outcomes": outcomes, "score": finish}[args.action](
            args.work
        )


if __name__ == "__main__":
    main()

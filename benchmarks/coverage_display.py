"""Build, verify or replay the coverage data shown in the local workbench."""

from __future__ import annotations

import argparse
from pathlib import Path
import platform
import json

from . import (
    coverage as audit,
    coverage_expansion as trial,
    coverage_transfer as transfer,
    coverage_replication as replication,
    public_sources,
)
from .coverage_labels import release_labels
from .coverage_score import ARMS, executable, require
from .evidence_data import BASE, digest, load
from .public_sources import identity

CARD = BASE / "coverage-expansion-card.json"
EXCLUSIONS = BASE / "coverage-expansion-exclusions.json"
ORDER = ("continuation", "markdown", "followup", "reserve", "holdout", "development")


FOURTH_CARD = BASE / "coverage-transfer-card.json"
FOURTH_EXCLUSIONS = BASE / "coverage-transfer-exclusions.json"
LATEST_CARD = BASE / "coverage-replication-card.json"
LATEST_EXCLUSIONS = BASE / "coverage-replication-exclusions.json"


def view(data, expanded=None, transferred=None):
    first = audit.read_study("holdout")
    later = audit.read_study("final", first)
    previous = {"scores": {g: s["previous"] for g, s in data["scores"].items()}}
    current = {
        "groups": {g: [trial.select(r) for r in rows] for g, rows in data["groups"].items()},
        "scores": {g: s["revised"] for g, s in data["scores"].items()},
    }
    study = replication if transferred else transfer if expanded else trial
    fresh = study.NEW
    groups = (*transfer.NEW, *ORDER) if expanded else ORDER
    if transferred:
        groups = (*replication.NEW, *groups)
    prior = transferred or expanded or later
    card = audit.build_card(previous, current, groups, stage=study.STAGE)
    if transferred:
        card["fourth"] = digest(transfer.RESULTS)
    if expanded:
        card["third"] = digest(trial.RESULTS)
    card["second"] = digest(trial.run.result_path("final"))
    card["lock"] = data["lock"]
    card["scored"] = data["scored"]
    for group, cohort in card["cohorts"].items():
        changed = data["scores"][group]["paired"]
        cohort["paired"] = changed
        cohort["fresh"] = group in fresh
        original = first["scores"].get(group, later["scores"].get(group))
        if expanded:
            versions = [
                first["scores"].get(group),
                later["scores"].get(group),
                expanded["scores"].get(group, {}).get("revised"),
                *([transferred["scores"].get(group, {}).get("revised")] if transferred else []),
                current["scores"][group],
            ]
            cohort["history"] = [
                {k: v[k] for k in ("combined", "symptom_observed")} if v else None for v in versions
            ]
            original = original or next((v for v in versions[2:-1] if v), None)
            cohort["previous_examples"] = data["scores"][group]["previous"]["example"]["presented"]
            cohort["not_accepted"] = (
                cohort["score"]["example"]["presented"] - cohort["score"]["example"]["executable"]
            )
        cohort["initial"] = (
            {k: original[k] for k in ("combined", "symptom_observed", "total")} if original else None
        )
        old_rows = (
            [trial.select(row, "previous") for row in data["groups"][group]]
            if group in fresh
            else prior["groups"][group]
        )
        old = trial.coverage_set(old_rows)
        now = trial.coverage_set(current["groups"][group])
        original_hashes = {identity(row): row["sha256"] for row in data["groups"][group]}
        for case in cohort["cases"]:
            if transferred:
                # Validate new imports against the measured report without
                # embedding the original issue text in the interface.
                case["source_sha256"] = original_hashes[identity(case)]
            case["gained"] = identity(case) in now - old and case["status"] != "unconfirmed"
        cohort["losses"] = [
            audit._entry(row, arm, row[arm])
            for row in old_rows
            if identity(row) in old - now
            for arm in ARMS
            if arm in row and executable(row[arm])
        ]
        require(
            len({identity(c) for c in cohort["cases"] if c["gained"]}) == changed["gained"], "Missing gain."
        )
        require(len({identity(c) for c in cohort["losses"]}) == changed["lost"], "Missing loss.")
    return card, audit.build_exclusions(current)


def rebuild(write=False, *, previous=False, fourth=False):
    data = trial.check() if previous else transfer.check() if fourth else replication.check()
    with release_labels():
        if previous:
            card, excluded = view(data)
        else:
            expanded = load(trial.RESULTS)
            old_card, old_excluded = view(expanded)
            require(
                old_card == load(CARD) and old_excluded == load(EXCLUSIONS),
                "Earlier display or exclusions changed.",
            )
            if fourth:
                card, excluded = view(data, expanded)
            else:
                transferred = load(transfer.RESULTS)
                fourth_card, fourth_excluded = view(transferred, expanded)
                require(
                    fourth_card == load(FOURTH_CARD) and fourth_excluded == load(FOURTH_EXCLUSIONS),
                    "Fourth display or exclusions changed.",
                )
                card, excluded = view(data, expanded, transferred)
    files = (
        (CARD, EXCLUSIONS)
        if previous
        else (FOURTH_CARD, FOURTH_EXCLUSIONS)
        if fourth
        else (LATEST_CARD, LATEST_EXCLUSIONS)
    )
    for path, value in zip(files, (card, excluded), strict=True):
        if write:
            Path(path).write_text(
                json.dumps(value, ensure_ascii=False, allow_nan=False, indent=2) + "\n", encoding="utf-8"
            )
        require(load(path) == value, "Stale display or sampling exclusions.")
    print(
        f"Checked coverage display, {sum(len(v) for v in excluded['issues'].values())} issue IDs and {len(excluded['digests'])} distinct digests."
    )
    return data, card


def replay(data, issue):
    repo, sep, number = issue.lower().partition("#")
    require(sep and number.isdecimal(), "Use owner/project#123.")
    target = (repo, int(number))
    row = next((r for rows in data["groups"].values() for r in rows if identity(r) == target), None)
    require(row and not row["skip"], "Unknown or withheld issue.")
    study = (
        replication if "commands" in data["groups"] else transfer if "archive" in data["groups"] else trial
    )
    runtime = load(study.LOCK)["runtime"]
    require(runtime == platform.python_version(), f"Use the recorded CPython {runtime}.")
    report = public_sources.fetch([row])[target]
    payload = {k: row[k] for k in audit.FIELDS}
    payload.update(baseline=None, upgrade=None)
    if study is replication:
        (prediction,) = trial.run.measure([(payload, report)], {})
    else:
        (prediction,), _ = trial.archived_measure([(payload, report)], study.STAGE)
    for arm in ARMS:
        if item := prediction.get(arm):
            # Identical prior rows retain their original review key.
            expected = row.get(arm, {})
            if item["key"] != expected.get("key"):
                item["key"] = trial.key(row, item)
    reference = {k: audit._without_review(v) if k in ARMS else v for k, v in trial.select(row).items()}
    require(prediction == reference, "Prediction, action, readout or release set differs from the study.")
    print(f"Replayed {issue} with matching input, proposals and observation hashes.")
    for arm in ARMS:
        if arm in prediction:
            item = prediction[arm]
            print(
                f"{arm}  {item['operation']}  {len(item['observed'])} measured  {len(item['failed'])} failed"
            )


def report(card):
    for name, cohort in card["cohorts"].items():
        score = cohort["score"]
        ex = score["example"]
        previous = cohort["previous"]
        paired = cohort["paired"]
        print(name, "unseen" if cohort["fresh"] else "reused", "n =", score["total"])
        print(
            "  Curated",
            score["original"],
            "prior",
            previous["combined"],
            "revised",
            score["combined"],
            "symptom",
            score["symptom_observed"],
            "upgrades",
            score["upgrade_actions"],
            "target met",
            cohort["target_met"],
        )
        print("  Prior comparison", paired, "example grades", ex["grade_counts"])
        print(
            "  Example measurements",
            ex["measurements"],
            "failures",
            ex["failed"],
            "varied",
            ex["different_without_paths"],
            "named release symptoms",
            ex["symptom_on_affected"],
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    stage = parser.add_mutually_exclusive_group()
    stage.add_argument("--previous", action="store_true", help="Inspect the third evaluation.")
    stage.add_argument("--transfer", action="store_true", help="Inspect the fourth evaluation.")
    flag = parser.add_mutually_exclusive_group(required=True)
    flag.add_argument(
        "--check",
        action="store_true",
        help="Verify source, predictions, grades and the workbench summary offline.",
    )
    flag.add_argument(
        "--card", action="store_true", help="Refresh display and the future sampling exclusions."
    )
    flag.add_argument("--report", action="store_true", help="Print paired scores by sample.")
    flag.add_argument(
        "--replay", metavar="OWNER/REPO#ID", help="Read an exact public source and rerun the latest reader."
    )
    args = parser.parse_args()
    data, card = rebuild(args.card, previous=args.previous, fourth=args.transfer)
    if args.report:
        report(card)
    if args.replay:
        replay(data, args.replay)


if __name__ == "__main__":
    main()

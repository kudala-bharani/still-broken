"""Recompute scores from the initial blind study, with no model or network access."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from stillbroken.runner import catalog

from .device import DECISION, OFFLINE, load_results
from .evaluate import (
    DATASETS,
    aggregate,
    evaluate,
    failed_outcome,
    fingerprint,
    load_cases,
    report_path,
    score,
)

ARCHIVE = Path(__file__).with_name("archive") / "v1.json"
HOLDOUT_ARCHIVE = ARCHIVE.with_name("v1-holdout.json")
MODES = {"original": ("local", "rules", "device"), "holdout": ("local", "rules")}


def _counts(splits: dict) -> dict:
    return {key: group["modes"] for key, group in splits.items()}


def freeze(report: dict, sources: dict, timings: dict | None = None, *, dataset: str = "original") -> dict:
    """Keep structured decisions without duplicating issue text, scores or source code."""
    fields = (
        "schema_version",
        "dataset_sha256",
        "catalog_sha256",
        "local_model",
        "title",
        "description",
    )
    modes = MODES[dataset]
    if "device" in modes:
        fields += ("device_info", "device_meta")
    if timings and any(
        timings[key] != report[key] for key in ("dataset_sha256", "catalog_sha256", "local_model")
    ):
        raise ValueError("The timing run must describe the archived model and dataset.")
    if tuple(report["splits"]) != DATASETS[dataset][1] or any(
        set(case["results"]) != set(modes) for case in report["cases"]
    ):
        raise ValueError("The archive must contain all required modes and splits.")
    decisions = {
        case["id"]: {mode: {field: case["results"][mode][field] for field in DECISION} for mode in modes}
        for case in report["cases"]
    }
    return {
        **{key: report[key] for key in fields},
        "source_sha256": sources,
        "timings": timings,
        "counts": _counts(report["splits"]),
        "decisions_sha256": fingerprint(decisions),
        "decisions": decisions,
    }


def load_archive(path: Path | None = None, *, dataset: str = "original") -> dict:
    """Rebuild the scorecard. A recorded inference error remains a failed prediction."""
    if path is None:
        path = ARCHIVE if dataset == "original" else HOLDOUT_ARCHIVE
    saved = json.loads(path.read_text(encoding="utf-8"))
    source, groups = DATASETS[dataset]
    modes = MODES[dataset]
    probes = catalog()
    rows = load_cases(probes, source)
    if saved["dataset_sha256"] != fingerprint(rows):
        raise ValueError("The dataset changed. Keep the archived fixture stable.")
    decisions = saved.pop("decisions")
    if saved["decisions_sha256"] != fingerprint(decisions):
        raise ValueError("The archived decisions changed.")
    if set(decisions) != {row["id"] for row in rows}:
        raise ValueError("The archive must contain one decision group per initial report.")
    for row in rows:
        actual = decisions[row["id"]]
        if set(actual) != set(modes):
            raise ValueError(f"Invalid list of archived modes for {row['id']}.")
        row["results"] = {
            mode: failed_outcome(row["expected"], "No valid plan was returned.")
            if raw["status"] == "error"
            else score(row["expected"], raw)
            for mode, raw in actual.items()
        }
    splits = aggregate(rows, modes, groups)
    if saved.pop("counts") != _counts(splits):
        raise ValueError("Archived scores no longer match the recorded decisions.")
    return {**saved, "splits": splits, "cases": rows}


def compare(initial: dict, current: dict) -> dict:
    """List paired changes. Net counts alone can hide newly broken cases."""
    if any(initial[key] != current[key] for key in ("schema_version", "dataset_sha256", "catalog_sha256")):
        raise ValueError("Paired comparisons require matching cases, labels and catalog.")
    before = {row["id"]: row for row in initial["cases"]}
    after = {row["id"]: row for row in current["cases"]}
    if before.keys() != after.keys():
        raise ValueError("A comparison requires the same report IDs in both scorecards.")
    for report in (initial, current):
        cases = [{key: value for key, value in row.items() if key != "results"} for row in report["cases"]]
        if fingerprint(cases) != report["dataset_sha256"]:
            raise ValueError("Expected complete, unaltered reports for comparison.")
    changes = {}
    for split, group in initial["splits"].items():
        keys = [key for key in before if before[key]["split"] == split]
        changes[split] = {}
        for mode in group["modes"]:
            if mode not in current["splits"][split]["modes"]:
                continue
            metrics = {}
            for metric in ("route_correct", "strict_correct"):
                old = {key for key in keys if before[key]["results"][mode][metric]}
                new = {key for key in keys if after[key]["results"][mode][metric]}
                metrics[metric] = {
                    "gained": sorted(new - old),
                    "lost": sorted(old - new),
                    "both_correct": len(old & new),
                    "both_wrong": len(keys) - len(old | new),
                }
            changes[split][mode] = metrics
    return changes


def reproduce(initial: dict, dataset: str) -> int:
    """Verify the initial planner source before replaying its two offline modes."""
    root = ARCHIVE.parents[2]
    expected = {
        name: digest
        for name, digest in initial["source_sha256"].items()
        if name.startswith("stillbroken/planner/")
    }
    sources = {
        path.relative_to(root).as_posix(): hashlib.sha256(
            path.read_text(encoding="utf-8").encode()
        ).hexdigest()
        for path in (root / "stillbroken" / "planner").glob("*.py")
    }
    if not expected or sources != expected:
        raise ValueError("Apply the v1 patch in a temporary copy first. See docs/evaluation.md.")
    from stillbroken.planner import plan, planner_info

    probes = catalog()
    if (
        fingerprint(probes) != initial["catalog_sha256"]
        or planner_info()["local"] != initial["local_model"]
    ):
        raise ValueError("The archived catalog or model version does not match.")
    path, splits = DATASETS[dataset]
    actual = evaluate(load_cases(probes, path), probes, plan, splits=splits)
    archived = {row["id"]: row["results"] for row in initial["cases"]}
    checked = 0
    for row in actual["cases"]:
        for mode, result in row["results"].items():
            if result != archived[row["id"]][mode]:
                raise ValueError(f"Original {mode} prediction changed for {row['id']}.")
            checked += 1
    return checked


def main(argv: list[str] | None = None) -> None:
    from .run import report

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--dataset", choices=DATASETS, default="original", help="Select the archived dataset."
    )
    action = parser.add_mutually_exclusive_group()
    action.add_argument(
        "--check", action="store_true", help="Verify archived decisions, labels and aggregate counts."
    )
    action.add_argument(
        "--compare", action="store_true", help="Compare archived decisions to the latest snapshot."
    )
    action.add_argument(
        "--reproduce", action="store_true", help="Rerun both offline modes in a copy restored to v1."
    )
    parser.add_argument(
        "--output", type=report_path, help="Export the archive or the paired change report."
    )
    args = parser.parse_args(argv)
    try:
        initial = load_archive(dataset=args.dataset)
        if args.reproduce:
            checked = reproduce(initial, args.dataset)
            print(f"Reproduced {checked} archived offline decisions.")
        if args.compare:
            path = OFFLINE if args.dataset == "original" else OFFLINE.with_name("holdout-results.json")
            result = compare(initial, load_results(path))
        else:
            result = initial
    except (KeyError, ValueError, TypeError, OSError) as exc:
        parser.error(f"Archive verification failed ({exc}).")
    if args.compare:
        print("Changes from the original model to the current one")
        for split, models in result.items():
            for mode, scores in models.items():
                route, strict = scores["route_correct"], scores["strict_correct"]
                print(
                    f"{split} {mode}: routing +{len(route['gained'])}/-{len(route['lost'])}, "
                    f"strict +{len(strict['gained'])}/-{len(strict['lost'])}."
                )
    else:
        report(initial)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()

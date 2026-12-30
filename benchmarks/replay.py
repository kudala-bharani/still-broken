"""Replay fixed catalog cases against local wheels and compare the evidence and decision."""

from __future__ import annotations

import argparse
import copy
import json
import sys
from pathlib import Path
from typing import Callable

from stillbroken.decision import assess
from stillbroken.runner import catalog, run_matrix

from .evaluate import DATASETS, evaluate, fingerprint, load_cases, report_path

REFERENCES = Path(__file__).with_name("references.json")
REFERENCE_FILES = {
    "original": REFERENCES,
    "holdout": REFERENCES.with_name("holdout-references.json"),
    "validation": REFERENCES.with_name("validation-references.json"),
}


def compare_release(row: dict, ref: dict) -> list[str]:
    """A green row alone cannot prove that the approved checks ran."""
    version = row["version"]
    failures = set(ref["failures"].get(version, []))
    status = "pass" if not failures else "fail" if failures == set(ref["symptoms"]) else "partial"
    errors = []
    if row["status"] != status or row["error"]:
        errors.append(f"Expected {status}, got {row['status']}.")
    if row["yanked"] != (version in ref["yanked"]):
        errors.append("Release withdrawal metadata changed.")

    expected = ref["symptoms"] | ref["controls"]
    checks = {check["id"]: check for check in row["checks"]}
    if set(checks) != set(expected) or len(checks) != len(row["checks"]):
        errors.append("Checks are missing, duplicated or unexpected.")
    for key in expected.keys() & checks.keys():
        check = checks[key]
        kind = "symptom" if key in ref["symptoms"] else "control"
        should_fail = key in failures
        if check["kind"] != kind or check["expected"] != expected[key]:
            errors.append(f"Changed assertion for {key}.")
        if check["status"] != ("fail" if should_fail else "pass"):
            errors.append(f"Incorrect outcome for {key}.")
        observed = check["observed"]
        reference = ref["failure_values"][key] if should_fail else expected[key]
        # CPython can change exception wording across minor releases.
        if should_fail and reference in {"TypeError", "IndexError", "AttributeError"}:
            observed = str(observed).partition(": ")[0]
        if observed != reference:
            errors.append(f"Observation disagrees with the reference for {key}.")
    return [f"{version} — {message}" for message in sorted(errors)]


def compare_matrix(matrix: dict, expected: dict, ref: dict) -> tuple[dict, list[str]]:
    """Check the whole release selection, including which upgrades are eligible."""
    errors = []
    if matrix["probe_id"] != expected["probe_id"] or matrix["params"] != expected["params"]:
        errors.append("The runner changed the approved plan.")
    if [r["version"] for r in matrix["releases"]] != ref["versions"]:
        errors.append("The tested release set changed.")
    for row in matrix["releases"]:
        errors.extend(compare_release(row, ref))
    result = assess(matrix, expected["reported_version"])
    if result["code"] != ref["code"] or result["candidate"] != ref["candidate"]:
        errors.append("The recommended action or candidate release changed.")
    return result, errors


def policy_checks(matrices: dict) -> list[dict]:
    """Vary one decision input at a time. These are controls, never new issue families."""
    results = []

    def check(label, matrix, code, *, reported=None, target=None):
        decision = assess(matrix, reported, target)
        results.append(
            {
                "label": label,
                "expected": code,
                "actual": decision["code"],
                "candidate": decision["candidate"],
                "correct": decision["code"] == code and decision["candidate"] is None,
            }
        )

    fields = matrices["nonmapping"]
    early = fields["releases"]
    check("One symptom remains", dict(fields, releases=early[:2]), "partial")
    check("Only the withdrawn version passes", dict(fields, releases=early[:3]), "limited")
    check("Clean releases require a newer Python", fields, "limited", target="3.10")
    check("Only passing evidence", dict(fields, releases=early[-2:]), "not_reproduced")
    check("Reported version missing", fields, "inconclusive", reported="1.8.1")
    check("Reported version passes", fields, "not_reproduced", reported="1.9.1")

    broken = copy.deepcopy(fields)
    for item in broken["releases"][-1]["checks"]:
        if item["kind"] == "control":
            item.update(status="fail", observed="synthetic control failure")
    check("Inconsistent control on the latest release", broken, "inconclusive")
    return results


def replay(
    rows: list[dict],
    refs: dict,
    run: Callable = run_matrix,
    planner: Callable | None = None,
    recorded_device: dict | None = None,
    *,
    validation: bool = False,
) -> dict:
    splits = tuple(key for key in ("eval", "dev") if any(row["split"] == key for row in rows))
    positives = {
        row["id"]: row for row in rows if row["split"] in splits and row["expected"]["status"] == "ready"
    }
    if refs.keys() != positives.keys():
        raise ValueError("Every supported primary or development case needs one reference.")
    modes = ()
    plans = {}
    if planner:
        if validation:
            from .validation import MODES, measure

            modes = MODES
            result = measure(rows, catalog(), planner)
        else:
            modes = ("local", "rules")
            result = evaluate(rows, catalog(), planner, modes=modes, splits=splits)
        plans = {row["id"]: row["results"] for row in result["cases"]}
    if recorded_device is not None:
        if (
            not recorded_device.get("device_info")
            or recorded_device["dataset_sha256"] != fingerprint(rows)
            or recorded_device["catalog_sha256"] != fingerprint(catalog())
        ):
            raise ValueError("The archived device decisions require a matching benchmark and catalog.")
        # load_results re-scores the recorded decisions against the verified input labels.
        for row in recorded_device["cases"]:
            plans.setdefault(row["id"], {})["device"] = row["results"]["device"]
        modes += ("device",)

    cases = []
    matrices = {}
    for key, item in positives.items():
        expected = item["expected"]
        matrix = run(expected["probe_id"], expected["params"])
        matrices[key] = matrix
        decision, errors = compare_matrix(matrix, expected, refs[key])
        # Identical normalized inputs share the same wheel execution. Never give a
        # planner credit for an outcome produced with a different reference plan.
        complete = {mode: plans[key][mode]["strict_correct"] and not errors for mode in modes}
        checks = [check for row in matrix["releases"] for check in row["checks"]]
        cases.append(
            {
                "id": key,
                "split": item["split"],
                "probe_id": matrix["probe_id"],
                "versions": {row["version"]: row["status"] for row in matrix["releases"]},
                "symptoms": sum(check["kind"] == "symptom" for check in checks),
                "controls": sum(check["kind"] == "control" for check in checks),
                "code": decision["code"],
                "candidate": decision["candidate"],
                "evidence_matches": not errors,
                "end_to_end": complete,
                "errors": errors,
            }
        )

    groups = {}
    for split in splits:
        group = [case for case in cases if case["split"] == split]
        groups[split] = {
            "supported": len(group),
            "evidence_matches": sum(case["evidence_matches"] for case in group),
            "end_to_end": {mode: sum(case["end_to_end"][mode] for case in group) for mode in modes},
        }
    return {
        "schema_version": 1,
        **({"device_info": recorded_device["device_info"]} if recorded_device else {}),
        "python": sys.version.split()[0],
        "dataset_sha256": fingerprint(rows),
        "reference_sha256": fingerprint(refs),
        "release_rows": sum(len(c["versions"]) for c in cases),
        "controls": sum(c["controls"] for c in cases),
        "symptoms": sum(c["symptoms"] for c in cases),
        "splits": groups,
        "policy_controls": policy_checks(matrices) if "nonmapping" in matrices else [],
        "cases": cases,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--dataset", choices=REFERENCE_FILES, default="original", help="Select the reference inputs."
    )
    parser.add_argument("--output", type=report_path, help="Save the replay report in JSON.")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--runner-only", action="store_true", help="Skip scoring planner decisions.")
    modes.add_argument(
        "--archived-device",
        action="store_true",
        help="Score recorded Apple choices against fresh wheel results. No device inference.",
    )
    args = parser.parse_args(argv)

    planner = None
    recorded_device = None
    validation = args.dataset == "validation"
    if validation:
        if args.archived_device:
            parser.error("Validation covers the three offline modes only.")
        from .validation import dispatch, load_validation

        rows = load_validation(catalog())
        if not args.runner_only:
            planner = dispatch
    else:
        rows = load_cases(catalog(), DATASETS[args.dataset][0])
        if not args.runner_only:
            from stillbroken.planner import plan

            planner = plan
    if args.archived_device:
        from stillbroken.planner import planner_info
        from .device import OFFLINE, load_results

        path = OFFLINE if args.dataset == "original" else OFFLINE.with_name("holdout-results.json")
        recorded_device = load_results(path)
        if (
            not recorded_device.get("device_info")
            or recorded_device["local_model"] != planner_info()["local"]
        ):
            parser.error("A matching device snapshot is required. Run benchmarks.device --check.")
        print(f"Using recorded choices from {recorded_device['device_info']}")
    refs = json.loads(REFERENCE_FILES[args.dataset].read_text(encoding="utf-8"))
    try:
        result = replay(rows, refs, planner=planner, recorded_device=recorded_device, validation=validation)
    except ValueError as exc:
        parser.error(str(exc))
    print(
        f"{result['release_rows']} release rows, {result['symptoms']} symptom checks, "
        f"{result['controls']} controls"
    )
    for split, group in result["splits"].items():
        total = group["supported"]
        print(f"{split}: {group['evidence_matches']}/{total} reference matrices matched.")
        for mode, correct in group["end_to_end"].items():
            print(f"  {mode}: {correct}/{total} exact plans with matching evidence and decision.")
    controls = result["policy_controls"]
    failures = [row["label"] for row in controls if not row["correct"]]
    if controls:
        print(f"{len(controls) - len(failures)}/{len(controls)} policy controls passed.")
    for label in failures:
        print(f"Policy mismatch: {label}", file=sys.stderr)
    for case in result["cases"]:
        for message in case["errors"]:
            print(f"{case['id']}: {message}", file=sys.stderr)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return int(bool(failures) or any(case["errors"] for case in result["cases"]))


if __name__ == "__main__":
    raise SystemExit(main())

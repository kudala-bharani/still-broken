"""Post-hoc replay of every ready validation proposal as if accepted without review."""

from __future__ import annotations

import argparse
import json
import platform
from pathlib import Path

from stillbroken import service
from stillbroken.decision import assess
from stillbroken.runner import catalog, preview_checks, release_info

from .decision_study import read
from .evaluate import fingerprint, score
from .replay import REFERENCE_FILES, compare_matrix
from .validation import CASES, MODES, RESULTS

SNAPSHOT = Path(__file__).with_suffix(".json")
WHEELS = CASES.parents[1] / "stillbroken/runner/wheels.lock.json"
# Bind both the recorded proposals and the reference actions before executing anything.
INPUTS_SHA256 = "7f0426d47d7e4eb5117a287a0fdf81b71edc87a5d8908fc5d1266a61e2c1013b"


def restore(request: dict, probe: dict, saved: dict, python: str) -> dict:
    """Rebuild observations against the local assertions and release metadata, without wheels."""
    checks = preview_checks(request["probe_id"], request["params"])
    releases = []
    for release in release_info(probe["package"]):
        if release["version"] not in probe["releases"]:
            continue
        row = saved["releases"][release["version"]]
        observed = []
        for check in checks:
            value = row["observed"][check["id"]]
            status = "pass" if value == check["expected"] else "fail"
            observed.append(dict(check, observed=value, status=status))
        releases.append(dict(release, status=row["status"], checks=observed, error=None))
    matrix = dict(probe_id=request["probe_id"], params=request["params"], releases=releases, python=python)
    return {"matrix": matrix, "decision": assess(matrix, request["reported"])}


def record(request: dict, probe: dict, result: dict) -> dict:
    """Keep only bounded inputs, release observations and the resulting action."""
    matrix, action = result["matrix"], result["decision"]
    releases = matrix["releases"]
    if (
        matrix["probe_id"] != request["probe_id"]
        or matrix["params"] != request["params"]
        or action["reported"] != request["reported"]
        or [r["version"] for r in releases] != probe["releases"]
        or any(r["error"] or r["status"] == "error" for r in releases)
        or any(w["kind"] == "error" for w in action["warnings"])
    ):
        raise ValueError(
            f"Incomplete or changed release evidence for {probe['id']}. Check the local wheels."
        )
    return {
        **request,
        "code": action["code"],
        "candidate": action["candidate"],
        "releases": {
            r["version"]: {"status": r["status"], "observed": {c["id"]: c["observed"] for c in r["checks"]}}
            for r in releases
        },
    }


def summarize(cases: dict, plans: list, mode: str) -> dict:
    ready = [case[mode] for case in cases.values() if mode in case]
    upgrades = [r for r in ready if plans[r["plan"]]["candidate"] is not None]
    return {
        "ready": len(ready),
        "exact_plans": sum(r["match"] == "exact" for r in ready),
        "upgrades": len(upgrades),
        **{
            f"{kind}_upgrades": sum(r["match"] == kind for r in upgrades)
            for kind in ("exact", "unsupported", "clarify", "altered")
        },
        "coincident_upgrades": sum(r["match"] == "altered" and r["action_matches"] for r in upgrades),
    }


def measure(saved: dict | None = None) -> dict:
    """Use only the recorded plans. Identical requests share one service call across modes."""
    study, refs = read(RESULTS), read(REFERENCE_FILES["validation"])
    probes = catalog()
    if (
        fingerprint([study, refs]) != INPUTS_SHA256
        or study["dataset_sha256"] != fingerprint(read(CASES))
        or study["catalog_sha256"] != fingerprint(probes)
    ):
        raise ValueError("The frozen validation inputs, proposals, references or catalog changed.")
    by_id = {p["id"]: p for p in probes}
    python = platform.python_version() if saved is None else saved["python"]
    cases, indices, plans, matrices = {}, {}, [], []
    for row in study["cases"]:
        key, expected = row["id"], row["expected"]
        cases[key] = {}
        for mode in MODES:
            proposal = score(expected, row["results"][mode])
            if proposal["status"] != "ready":
                continue
            request = {
                "probe_id": proposal["probe_id"],
                "params": proposal["params"],
                "reported": proposal["reported_version"],
            }
            index = indices.setdefault(fingerprint(request), len(plans))
            if index == len(plans):
                probe = by_id[request["probe_id"]]
                result = (
                    service.investigate(request)
                    if saved is None
                    else restore(request, probe, saved["plans"][index], python)
                )
                plans.append(record(request, probe, result))
                matrices.append(result["matrix"])
            plan = plans[index]
            match, agrees = expected["status"], None
            if match == "ready":
                match = "exact" if proposal["strict_correct"] else "altered"
                agrees = all(plan[k] == refs[key][k] for k in ("code", "candidate"))
                if match == "exact":
                    _, errors = compare_matrix(matrices[index], expected, refs[key])
                    if errors or not agrees:
                        raise ValueError(f"Evidence or action changed for the reference plan {key}.")
            cases[key][mode] = {"plan": index, "match": match, "action_matches": agrees}
    return {
        "schema_version": 1,
        "post_hoc": True,
        "dataset": "validation",
        "python": python,
        "inputs_sha256": INPUTS_SHA256,
        "recording_sha256": fingerprint([python, plans]),
        "wheels_sha256": fingerprint(read(WHEELS)),
        "total": len(cases),
        "distinct_plans": len(plans),
        "release_rows": sum(len(p["releases"]) for p in plans),
        "modes": {mode: summarize(cases, plans, mode) for mode in MODES},
        "cases": cases,
        "plans": plans,
    }


def load_results(*, replay: bool = False) -> dict:
    saved = read(SNAPSHOT)
    result = measure(saved)
    if fingerprint(result) != fingerprint(saved):
        raise ValueError("The archived inputs, observations, decisions or counts changed.")
    if replay and measure()["plans"] != result["plans"]:
        raise ValueError("The live release observations or actions differ from the recording.")
    return result


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--write", action="store_true", help="Run local wheels and refresh the diagnostic.")
    action.add_argument("--check", action="store_true", help="Recompute the saved decisions and counts.")
    action.add_argument("--replay", action="store_true", help="Run local wheels and compare the archive.")
    args = parser.parse_args(argv)
    try:
        if args.write:
            result = measure()
            SNAPSHOT.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8")
        else:
            result = load_results(replay=args.replay)
    except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError) as exc:
        parser.error(str(exc))
    source = "Checked archived" if args.check else "Recorded" if args.write else "Replayed"
    print(
        f"{source} post-hoc results for {result['total']} reports, {result['distinct_plans']} distinct plans, "
        f"{result['release_rows']} release rows."
    )
    for mode, counts in result["modes"].items():
        print(
            f"{mode} proposed {counts['ready']} plans. Of {counts['upgrades']} upgrade suggestions, "
            f"{counts['exact_upgrades']} used exact plans, {counts['unsupported_upgrades']} fell outside scope, "
            f"{counts['clarify_upgrades']} needed clarification and {counts['altered_upgrades']} changed inputs."
        )
        if counts["altered_upgrades"]:
            print(
                f"  The action and version still matched for {counts['coincident_upgrades']} "
                f"of {counts['altered_upgrades']} suggestions with changed inputs."
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

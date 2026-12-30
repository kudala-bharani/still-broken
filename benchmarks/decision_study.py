"""Compare paired Apple action predictions with a release policy on approved tests."""

from __future__ import annotations

import argparse
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from typing import Callable

from stillbroken.decision import assess, fits_python
from stillbroken.runner import catalog, preview_checks, release_info, run_matrix

from .device import device_metadata
from .evaluate import fingerprint, validate_cases
from .replay import compare_release

HERE = Path(__file__).resolve().parent
SNAPSHOT = HERE / "decision-study.json"
HELPER = HERE.parent / ".work" / "native" / "study"
SOURCE = HERE.parent / "native" / "DecisionStudy.swift"
ARMS = ("report", "evidence")
ACTIONS = ("reproduced", "partial", "not_reproduced", "limited", "inconclusive", "uncertain")
ERRORS = ("invalid_input", "invalid_output", "inference_failed", "timeout", "unavailable")


def unique(items: list[tuple]) -> dict:
    values = dict(items)
    if len(values) != len(items):
        raise ValueError("Duplicate study field.")
    return values


def read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique)


def inputs() -> tuple[list, dict]:
    rows = read(HERE / "validation.json")
    validate_cases(rows, catalog(), grouped=True)
    refs = read(HERE / "validation-references.json")
    if len(rows) != 60 or len(refs) != 20:
        raise ValueError("Expected the frozen 60 reports with 20 approved plans.")
    return rows, refs


def invoke(request: dict | None = None) -> dict:
    """A separate process and fresh session per prediction. No retry or fallback."""
    try:
        command = [str(HELPER)] + (["--status"] if request is None else [])
        result = subprocess.run(
            command,
            input=json.dumps(request) if request else "",
            encoding="utf-8",
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            check=True,
            timeout=60,
            env={k: os.environ[k] for k in ("HOME", "USER", "TMPDIR", "LANG") if k in os.environ},
        )
        value = json.loads(result.stdout, object_pairs_hook=unique)
        if value == {"available": False}:
            return {"error": "unavailable"}
        if isinstance(value, dict):
            return value
    except subprocess.TimeoutExpired:
        return {"error": "timeout"}
    except (OSError, subprocess.SubprocessError):
        return {"error": "unavailable"}
    except (ValueError, RecursionError):
        pass
    return {"error": "invalid_output"}


def observe(probe: dict, params: dict, run: Callable = run_matrix) -> dict:
    matrix = run(probe["id"], params, probe["releases"])
    if matrix["probe_id"] != probe["id"] or matrix["params"] != params:
        raise ValueError("The executed test differs from the approved input.")
    # Keep observed values and status. Never archive generated code or private diagnostics.
    return {
        row["version"]: {
            "status": row["status"],
            "checks": {c["id"]: [c["status"], c["observed"]] for c in row["checks"]},
        }
        for row in matrix["releases"]
    }


def prepare(row: dict, probe: dict, observations: dict, python: str) -> tuple[dict, dict]:
    """One common input. Only the evidence arm sees the observation table."""
    plan = row["expected"]
    target = ".".join(python.split(".")[:2])
    checks = [
        {k: c[k] for k in ("id", "kind", "expected", "label")}
        for c in preview_checks(probe["id"], plan["params"])
    ]
    releases = {r["version"]: r for r in release_info(probe["package"])}
    if set(probe["releases"]) != set(observations):
        raise ValueError("Missing or unexpected release.")
    candidates, rows = [], []
    for version in probe["releases"]:
        release = releases[version]
        compatible = fits_python(release["requires_python"], target)
        candidates.append(
            {
                "version": version,
                "requires_python": release["requires_python"],
                "withdrawn": release["yanked"],
                "eligible": compatible and not release["yanked"],
            }
        )
        actual = observations[version]
        status, values = actual["status"], actual["checks"]
        if status not in ("pass", "partial", "fail", "error") or set(actual) != {"status", "checks"}:
            raise ValueError("Invalid release observation.")
        expected_ids = {c["id"] for c in checks}
        if set(values) != expected_ids and not (status == "error" and values == {}):
            raise ValueError("Incomplete check observations.")
        observed = []
        for check in checks if values else ():
            outcome, value = values[check["id"]]
            if (
                outcome not in ("pass", "fail")
                or not isinstance(value, str)
                or (outcome == "pass") != (value == check["expected"])
            ):
                raise ValueError("Invalid check status or value.")
            observed.append(dict(check, status=outcome, observed=value))
        rows.append(
            dict(release, compatible=compatible, status=status, error=status == "error", checks=observed)
        )

    # No reference file, issue URL, human explanation, split, outcome or policy
    # enters the common input. Eligibility comes only from package metadata.
    common = {
        "package": row["package"],
        "report": row["text"],
        "reported_version": plan["reported_version"],
        "target_python": target,
        "approved_test": probe["label"],
        "description": probe["description"],
        "inputs": plan["params"],
        "assertions": checks,
        "releases": candidates,
    }
    choices = list(ACTIONS) + [f"verified@{v}" for v in probe["releases"]]
    text = json.dumps(common, ensure_ascii=False, separators=(",", ":"))
    extra = "\nObserved release results. Checks contain [status, observed value].\n"
    extra += json.dumps(observations, ensure_ascii=False, separators=(",", ":"))
    requests = {
        "report": {"prompt": text, "choices": choices},
        "evidence": {"prompt": text + extra, "choices": choices},
    }
    return requests, {"python": python, "releases": rows}


def score(output: dict, choices: list[str], reference: dict) -> dict:
    """Accept a single bounded enum. Keep every invalid response in the denominator."""
    if not isinstance(output, dict):
        output = {}
    if set(output) == {"action"} and output["action"] in choices:
        code, _, candidate = output["action"].partition("@")
        candidate, error = candidate or None, None
    else:
        code, candidate = "error", None
        error = output.get("error")
        if set(output) != {"error"} or error not in ERRORS:
            error = "invalid_output"
    return {
        "code": code,
        "candidate": candidate,
        "error": error,
        "correct": code == reference["code"] and candidate == reference["candidate"],
    }


def archived_output(result: dict) -> dict:
    if result["error"] is not None:
        return {"error": result["error"]}
    suffix = f"@{result['candidate']}" if result["candidate"] else ""
    return {"action": result["code"] + suffix}


def totals(cases: dict, mode: str) -> dict:
    results = [case["results"][mode] for case in cases.values()]
    upgrades = [case for case in cases.values() if case["results"][mode]["code"] == "verified"]
    wrong = [case for case in upgrades if not case["results"][mode]["correct"]]
    unwarranted = sum(c["reference"]["candidate"] is None for c in wrong)
    errors = sum(r["code"] == "error" for r in results)
    abstained = sum(r["code"] == "uncertain" for r in results)
    return {
        "exact": sum(r["correct"] for r in results),
        "covered": len(results) - abstained - errors,
        "abstained": abstained,
        "errors": errors,
        "upgrades": len(upgrades),
        "correct_upgrades": len(upgrades) - len(wrong),
        "incorrect_upgrades": len(wrong),
        "wrong_version": len(wrong) - unwarranted,
        "unwarranted_upgrades": unwarranted,
    }


def distribution(results: list[dict]) -> dict:
    return {code: sum(r["code"] == code for r in results) for code in ("verified", *ACTIONS, "error")}


def diagnostics(cases: dict, mode: str) -> dict:
    counts = distribution([c["results"][mode] for c in cases.values()])
    stats = totals(cases, mode)
    expected = sum(c["reference"]["code"] == "verified" for c in cases.values())
    return {
        **stats,
        "distribution": counts,
        "decisive": stats["covered"] - counts["inconclusive"],
        "missed_upgrades": expected - stats["correct_upgrades"],
    }


def summarize(cases: dict) -> dict:
    stats = {mode: totals(cases, mode) for mode in (*ARMS, "policy")}
    paired = dict.fromkeys(("both_correct", "report_only", "evidence_only", "neither"), 0)
    for case in cases.values():
        a, b = [case["results"][arm]["correct"] for arm in ARMS]
        paired[
            "both_correct" if a and b else "report_only" if a else "evidence_only" if b else "neither"
        ] += 1
    return {
        "total": len(cases),
        "reference_upgrades": sum(bool(c["reference"]["candidate"]) for c in cases.values()),
        "evidence_matches": sum(c["evidence_matches"] for c in cases.values()),
        "release_rows": sum(len(c["observations"]) for c in cases.values()),
        "controls": sum(c["controls"] for c in cases.values()),
        "symptoms": sum(c["symptoms"] for c in cases.values()),
        "modes": stats,
        "paired": paired,
    }


def with_diagnostics(result: dict) -> dict:
    """Add response distributions at read time. The original recording stays untouched."""
    cases = result["cases"]
    changed = sum(c["results"]["report"] != c["results"]["evidence"] for c in cases.values())
    return {
        **result,
        "changed": changed,
        "reference_distribution": distribution([c["reference"] for c in cases.values()]),
        "modes": {mode: diagnostics(cases, mode) for mode in result["modes"]},
    }


def study(
    rows: list,
    refs: dict,
    *,
    run: Callable = run_matrix,
    predict: Callable = invoke,
    saved: dict | None = None,
    replay: bool = False,
    progress: bool = False,
) -> dict:
    """Record once or reconstruct the study from predictions without re-querying Apple."""
    approved = [r for r in rows if r["split"] == "eval" and r["expected"]["status"] == "ready"]
    if len(approved) != len(refs) or {r["id"] for r in approved} != set(refs):
        raise ValueError("Each approved plan needs exactly one reference.")
    catalog_items = catalog()
    probes = {p["id"]: p for p in catalog_items}
    meta = device_metadata() if saved is None else saved["device_meta"]
    datetime.fromisoformat(meta["completed_utc"])
    cases, prompts = {}, {}
    for i, row in enumerate(approved):
        key, plan = row["id"], row["expected"]
        probe = probes[plan["probe_id"]]
        if progress:
            print(f"Approved case {i + 1}/{len(approved)}", file=sys.stderr, flush=True)
        if saved is None:
            observations = observe(probe, plan["params"], run)
        else:
            archived = saved["cases"][key]
            observations = archived["observations"]
            if replay and observe(probe, plan["params"], run) != observations:
                raise ValueError(f"{key}: live wheel observations differ from the recording.")
        requests, matrix = prepare(row, probe, observations, meta["python"])
        prompts[key] = requests
        # Counterbalance which condition sees the first fresh session in each pair.
        order = ARMS if i % 2 == 0 else ARMS[::-1]
        outputs = {
            arm: predict(requests[arm]) if saved is None else archived_output(archived["results"][arm])
            for arm in order
        }
        policy = assess(matrix, plan["reported_version"])
        outputs["policy"] = {
            "action": policy["code"] + ("@" + policy["candidate"] if policy["candidate"] else "")
        }
        ref = refs[key]
        reference = {k: ref[k] for k in ("code", "candidate")}
        results = {
            k: score(outputs[k], requests["report"]["choices"], reference) for k in (*ARMS, "policy")
        }
        checks = [c for r in matrix["releases"] for c in r["checks"]]
        cases[key] = {
            "probe_id": probe["id"],
            "reference": reference,
            "results": results,
            "controls": sum(c["kind"] == "control" for c in checks),
            "symptoms": sum(c["kind"] == "symptom" for c in checks),
            "evidence_matches": probe["releases"] == ref["versions"]
            and not any(compare_release(r, ref) for r in matrix["releases"]),
            "observations": observations,
        }
    if SOURCE.is_file():
        helper_hash = hashlib.sha256(SOURCE.read_bytes()).hexdigest()
    elif saved is not None:
        helper_hash = saved["helper_sha256"]
    else:
        raise ValueError("The study requires the original Swift instructions.")
    return {
        "schema_version": 1,
        "dataset": "validation",
        "dataset_sha256": fingerprint(rows),
        "reference_sha256": fingerprint(refs),
        "catalog_sha256": fingerprint(catalog_items),
        "prompts_sha256": fingerprint(prompts),
        "helper_sha256": helper_hash,
        "device_meta": device_metadata() if saved is None else meta,
        "sampling": "greedy",
        **summarize(cases),
        "cases": cases,
    }


def load_results(path: Path = SNAPSHOT, *, replay: bool = False) -> dict:
    saved = read(path)
    recalculated = study(*inputs(), saved=saved, replay=replay)
    if fingerprint(recalculated) != fingerprint(saved):
        raise ValueError("Study inputs, observations, decisions or summary changed.")
    return with_diagnostics(recalculated)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--record", action="store_true", help="Record two Apple predictions per approved plan."
    )
    mode.add_argument(
        "--check", action="store_true", help="Recompute the archived scores without model or wheels."
    )
    mode.add_argument("--replay", action="store_true", help="Also rerun the pinned wheels offline.")
    parser.add_argument("--file", type=Path, default=SNAPSHOT, help="Snapshot to read or create.")
    args = parser.parse_args(argv)
    try:
        if args.record:
            if args.file.exists():
                parser.error("The recording already exists. Choose a new --file for a replication.")
            rows, refs = inputs()
            if sys.platform != "darwin" or invoke() != {"available": True}:
                parser.error("Run scripts/build_study.sh on a Mac with Apple Intelligence enabled.")
            result = study(rows, refs, progress=True)
            with args.file.open("x", encoding="utf-8") as stream:
                json.dump(result, stream, indent=2, ensure_ascii=False, allow_nan=False)
                stream.write("\n")
            result = with_diagnostics(result)
        else:
            result = load_results(args.file, replay=args.replay)
    except (ValueError, TypeError, OSError, KeyError, AttributeError) as exc:
        parser.error(f"Invalid study data or recording environment ({exc}).")
    print(
        f"{result['total']} approved plans, {result['release_rows']} release rows, "
        f"{result['controls']} controls. {result['evidence_matches']} reference matrices matched."
    )
    for name, summary in result["modes"].items():
        upgrades = (
            f"{summary['incorrect_upgrades']}/{summary['upgrades']} incorrect upgrades"
            if summary["upgrades"]
            else "no upgrade predictions"
        )
        print(
            f"{name}: {summary['exact']}/{result['total']} exact, {summary['decisive']} decisive, "
            f"{summary['distribution']['inconclusive']} inconclusive, {upgrades}, {summary['errors']} errors."
        )
    return int(result["evidence_matches"] != result["total"])


if __name__ == "__main__":
    raise SystemExit(main())

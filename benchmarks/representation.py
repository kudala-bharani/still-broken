"""Post-hoc sensitivity check. Reformat the same evidence as lines and one table."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Callable

from . import decision_study as study

SNAPSHOT = study.HERE / "representation.json"


def render(common_request: dict, observations: dict) -> dict:
    """Reuse each scalar from the original payload, including actual check values."""
    data = json.loads(common_request["prompt"])

    def cell(value) -> str:
        return json.dumps(value, ensure_ascii=False).replace("|", r"\u007c")

    lines = [
        f"Package {data['package']} on Python {data['target_python']}",
        f"Reported version {cell(data['reported_version'])}",
        f"Report {cell(data['report'])}",
        f"Approved test {data['approved_test']}",
        data["description"],
        "Inputs " + ", ".join(f"{k}={cell(v)}" for k, v in data["inputs"].items()),
        "",
        "Check | Kind | Name | Expected value",
    ]
    for c in data["assertions"]:
        lines.append(f"{c['id']} | {c['kind']} | {c['label']} | {cell(c['expected'])}")
    ids = [c["id"] for c in data["assertions"]]
    lines.extend(
        [
            "",
            "Observed results from oldest to newest. Each check shows status and observed value.",
            "Version | Requires Python | Withdrawn | Eligible | Overall status | " + " | ".join(ids),
        ]
    )
    for release in data["releases"]:
        version = release["version"]
        observed = observations[version]
        checks = observed["checks"]
        cells = [
            version,
            cell(release["requires_python"]),
            cell(release["withdrawn"]),
            cell(release["eligible"]),
            observed["status"],
        ]
        for key in ids:
            cells.append(f"{checks[key][0]} {cell(checks[key][1])}" if key in checks else "unavailable")
        lines.append(" | ".join(cells))
    return {"prompt": "\n".join(lines), "choices": common_request["choices"]}


def compare(
    primary: dict, rows: list, *, predict: Callable = study.invoke, saved: dict | None = None
) -> dict:
    probes = {p["id"]: p for p in study.catalog()}
    requests, results, cases = {}, {}, {}
    paired = dict.fromkeys(("both_correct", "json_only", "table_only", "neither"), 0)
    changed = 0
    for row in rows:
        key = row["id"]
        if key not in primary["cases"]:
            continue
        previous = primary["cases"][key]
        observed = previous["observations"]
        original, _ = study.prepare(
            row, probes[previous["probe_id"]], observed, primary["device_meta"]["python"]
        )
        request = requests[key] = render(original["report"], observed)
        output = predict(request) if saved is None else study.archived_output(saved["results"][key])
        result = results[key] = study.score(output, request["choices"], previous["reference"])
        baseline = previous["results"]["evidence"]
        cases[key] = {"results": {"table": result}, "reference": previous["reference"]}
        a, b = baseline["correct"], result["correct"]
        paired["both_correct" if a and b else "json_only" if a else "table_only" if b else "neither"] += 1
        changed += result != baseline
    if set(results) != set(primary["cases"]):
        raise ValueError("Every approved case requires one table prediction.")
    return {
        "schema_version": 1,
        "post_hoc": True,
        "total": len(results),
        "primary_cases_sha256": study.fingerprint(primary["cases"]),
        "prompts_sha256": study.fingerprint(requests),
        "helper_sha256": primary["helper_sha256"],
        "device_meta": study.device_metadata() if saved is None else saved["device_meta"],
        "sampling": "greedy",
        "paired": paired,
        "changed": changed,
        "summary": study.diagnostics(cases, "table"),
        "results": results,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--record", action="store_true", help="Make one table prediction per recorded case.")
    mode.add_argument("--check", action="store_true", help="Recompute the paired scores offline.")
    parser.add_argument("--file", type=Path, default=SNAPSHOT)
    args = parser.parse_args(argv)
    try:
        primary, (rows, _) = study.load_results(), study.inputs()
        if args.record:
            if args.file.exists():
                parser.error("Choose a new --file to preserve the original diagnostic.")
            if sys.platform != "darwin" or study.invoke() != {"available": True}:
                parser.error("Run scripts/build_study.sh on a Mac with Apple Intelligence enabled.")
            result = compare(primary, rows)
            with args.file.open("x", encoding="utf-8") as stream:
                json.dump(result, stream, indent=2, allow_nan=False)
                stream.write("\n")
        else:
            saved = study.read(args.file)
            result = compare(primary, rows, saved=saved)
            if study.fingerprint(result) != study.fingerprint(saved):
                raise ValueError("The diagnostic inputs, choices or paired scores changed.")
    except (OSError, TypeError, KeyError, ValueError, AttributeError) as exc:
        parser.error(str(exc))
    summary = result["summary"]
    print(
        f"Post-hoc table: {summary['exact']}/{result['total']} exact, "
        f"{summary['decisive']} decisive, {summary['errors']} errors. "
        f"{result['changed']} changed relative to the original evidence arm."
    )
    print(result["paired"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

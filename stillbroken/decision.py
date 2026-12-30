"""Compute conservative conclusions from observations, without trusting an LLM.

A passing release does not establish a fix. Require a prior failure, clean
controls, and subsequent passing evidence. Material gaps remain visible.
"""

from __future__ import annotations

import re
from typing import Any

Row = dict[str, Any]
BROKEN = {"fail", "partial"}
TARGETS = tuple(f"3.{minor}" for minor in range(8, 16))


def version_tuple(text: str) -> tuple[int, ...]:
    if type(text) is not str or not re.fullmatch(r"[0-9]{1,4}\.[0-9]{1,4}\.[0-9]{1,4}", text):
        raise ValueError("Use a full release number such as 8.2.1.")
    return tuple(map(int, text.split(".")))


def fits_python(requirement: str | None, target: str) -> bool:
    """The pinned set uses only simple minimums. Treat unfamiliar rules as unknown."""
    if not requirement:
        return True
    match = re.fullmatch(r">=(\d+)\.(\d+)", requirement)
    return bool(match and tuple(map(int, target.split("."))) >= tuple(map(int, match.groups())))


def _checked_status(row: Row) -> str:
    """A failed control or missing observation is never evidence of a bug."""
    items = row["checks"]
    symptoms = [c["status"] for c in items if c["kind"] == "symptom"]
    controls = [c["status"] for c in items if c["kind"] == "control"]
    if (
        not symptoms
        or not controls
        or len(symptoms) + len(controls) != len(items)
        or len({c["id"] for c in items}) != len(items)
        or any(
            not isinstance(c.get("observed"), str)
            or (c["status"] == "pass") != (c["observed"] == c["expected"])
            for c in items
        )
        or any(c != "pass" for c in controls)
        or not set(symptoms) <= {"pass", "fail"}
        or row.get("error")
    ):
        return "error"
    expected = symptoms[0] if len(set(symptoms)) == 1 else "partial"
    return expected if expected == row["status"] else "error"


def _links(rows: list[Row]) -> list[Row]:
    """Only describe changes for the same check on adjacent, valid observations."""
    changes = []
    for previous, current in zip(rows, rows[1:]):
        if "error" in (previous["status"], current["status"]):
            continue
        before = {c["id"]: c for c in previous["checks"]}
        for check in current["checks"]:
            old = before.get(check["id"])
            if not old or old["status"] == check["status"]:
                continue
            changes.append(
                {
                    "id": check["id"],
                    "label": check["label"],
                    "before": previous["version"],
                    "after": current["version"],
                    "from_status": old["status"],
                    "to_status": check["status"],
                }
            )
    return changes


def assess(matrix: Row, reported: str | None = None, target_python: str | None = None) -> Row:
    """Classify the tested releases, never inferring behavior in untested gaps.

    The target interpreter is a metadata filter only. Tests always run on the
    interpreter in the matrix. A lower minimum is not proof of compatibility.
    """
    if reported is not None:
        version_tuple(reported)
    runtime = matrix["python"]
    target = target_python or ".".join(runtime.split(".")[:2])
    if target not in TARGETS:
        raise ValueError("Choose a supported Python version.")
    rows = sorted(matrix["releases"], key=lambda x: version_tuple(x["version"]))
    if not rows or len({r["version"] for r in rows}) != len(rows):
        raise ValueError("Choose distinct releases to compare.")

    observations = []
    warnings = []
    expected_set = max(
        ({(c["id"], c["kind"], c["expected"]) for c in r["checks"]} for r in rows),
        key=len,
    )
    for row in rows:
        version = row["version"]
        status = _checked_status(row)
        if {(c["id"], c["kind"], c["expected"]) for c in row["checks"]} != expected_set:
            status = "error"
        eligible = fits_python(row["requires_python"], target) and row["compatible"] and not row["yanked"]
        if row["yanked"]:
            warnings.append(
                {
                    "version": version,
                    "kind": "yanked",
                    "message": f"{version} was yanked. {row['yanked_reason'] or 'Excluded from upgrade advice.'}",
                }
            )
        elif not eligible:
            warnings.append(
                {
                    "version": version,
                    "kind": "python",
                    "message": f"{version} does not meet the selected Python constraints.",
                }
            )
        if status == "error":
            warnings.append(
                {
                    "version": version,
                    "kind": "error",
                    "message": f"Check setup or controls on {version} before relying on it.",
                }
            )
        observations.append(dict(row, status=status, eligible=eligible))

    index = {r["version"]: r for r in observations}
    baseline = index.get(reported)
    failing = [r for r in observations if r["status"] in BROKEN]
    current = observations[-1]
    latest = current["version"]
    last_fail = failing[-1]["version"] if failing else None
    # A later failure invalidates earlier upgrade suggestions. A later setup
    # error also breaks the run of evidence. Never skip over one silently.
    passing_tail = []
    for row in reversed(observations):
        if row["status"] != "pass":
            break
        if row["eligible"]:
            passing_tail.append(row)
    interrupted = last_fail and any(
        row["status"] == "error" and version_tuple(row["version"]) > version_tuple(last_fail)
        for row in observations
    )
    candidate = passing_tail[-1] if passing_tail else None
    candidate_version = None
    ask = "Could you share the smallest failing input and your exact package and Python versions?"
    if reported and not baseline:
        code, heading = "inconclusive", "Reported release not tested"
        detail = f"The run did not include {reported}. Other releases cannot confirm the original behavior."
        action = f"Check {reported} directly or ask for a supported reproduction."
    elif interrupted or current["status"] == "error" or (baseline and baseline["status"] == "error"):
        code, heading = "inconclusive", "More evidence needed"
        detail = "A setup or control check failed on a release needed for this comparison."
        action = "Inspect the error and rerun before recommending a change."
    elif baseline and baseline["status"] == "pass":
        code, heading = "not_reproduced", "Reported failure not reproduced"
        detail = f"All selected checks passed on the reported release, {reported}."
        if current["status"] in BROKEN:
            heading = f"Passed on {reported}, failing on {latest}"
            detail += f" The failure on {latest} may be a separate regression."
        else:
            detail += " The report may need different inputs."
        action = ask
    elif current["status"] in BROKEN:
        partial = current["status"] == "partial"
        code = "partial" if partial else "reproduced"
        heading = f"{'Partial failure' if partial else 'Still reproduces'} on {latest}"
        broken = [s for s in current["checks"] if s["kind"] == "symptom" and s["status"] == "fail"]
        detail = (
            "Failing checks on the newest tested release: " + ", ".join(s["label"] for s in broken) + "."
        )
        action = "Keep the report open and attach the failing checks."
    elif not failing:
        if any(row["status"] == "error" for row in observations):
            code, heading = "inconclusive", "Evidence incomplete"
            detail = "No symptom failed, but some checks could not be verified."
            action = "Resolve the setup or control errors and retry."
        else:
            code, heading = "not_reproduced", "No failure reproduced"
            detail = (
                "Every selected test passed. That does not establish that the original problem is fixed."
            )
            action = ask
    elif not candidate:
        code, heading = "limited", "No eligible upgrade verified"
        detail = f"The checks passed on {latest}, but no passing release after {last_fail} met all release constraints."
        action = "Review the Python requirement and any yanked releases before choosing a version."
    else:
        code = "verified"
        candidate_version = candidate["version"]
        heading = f"Verified on {candidate_version}"
        detail = (
            f"{candidate_version} is the first eligible release tested after {last_fail} "
            "where all selected checks passed."
        )
        if candidate_version != latest:
            detail += f" The checks also passed on {latest}."
        action = f"Try {candidate_version} in the reporter’s environment and confirm the result."

    if target != ".".join(runtime.split(".")[:2]):
        warnings.append(
            {
                "version": None,
                "kind": "runtime",
                "message": f"Python {target} filters package metadata only. Tests ran on Python {runtime}.",
            }
        )

    # Keep each claim traceable to release and check IDs for review and export.
    versions = []
    for row in observations:
        checks = [c for c in row["checks"] if c["kind"] == "symptom"]
        versions.append(
            {
                "version": row["version"],
                "eligible": row["eligible"],
                "status": row["status"],
                "failed": [c["id"] for c in checks if c["status"] == "fail"],
                "passed": [c["id"] for c in checks if c["status"] == "pass"],
            }
        )
    return {
        "code": code,
        "heading": heading,
        "detail": detail,
        "action": action,
        "candidate": candidate_version,
        "reported": reported,
        "latest": latest,
        "target_python": target,
        "last_failure": last_fail,
        "warnings": warnings,
        "versions": versions,
        "transitions": _links(observations),
    }


def scope_text(matrix: Row) -> str:
    """Describe exactly the verified recipe without copying report-specific identifiers."""
    if matrix.get("releases") and all(row["status"] == "error" for row in matrix["releases"]):
        return "No selected release produced a reliable result for this test."
    probe = matrix.get("probe_id")
    p = matrix.get("params", {})
    if probe == "jsonpath-nonmapping":
        methods = {"both": "update and filter", "filter": "filter only", "update": "update only"}
        inputs = {
            "both": "a one-item list containing the field name and a string equal to it",
            "list": "a one-item list containing the field name",
            "string": "a string equal to the field name",
        }
        return (
            f"I tested {methods[p['operations']]} on {inputs[p['inputs']]}. "
            "I expected the returned value to match the original input."
        )
    if probe == "jsonpath-negative-index":
        return f"I looked up index {p['index']} in a flat array of length {p['size']}."
    if probe == "jsonpath-full-path":
        return "I checked whether two wildcard matches could use their full paths as dictionary keys."
    if probe == "click-typed-flag":
        setting = "an explicit click.BOOL type" if p["typed"] else "an inferred type"
        return (
            f"I tested a boolean flag with {setting}. "
            "I expected it to print True when supplied and False when omitted."
        )
    if probe == "click-optional-value":
        expected = "1" if p["kind"] == "integer" else "‘Flag’"
        return f"I tested a bare {p['kind']} option and expected its flag value of {expected}."
    if probe == "click-float-clamp":
        return (
            f"I checked whether FloatRange clamps values outside {p['minimum']} to {p['maximum']} "
            "and returns floats at both boundaries."
        )
    if probe == "click-exit-stderr":
        return (
            "I checked whether CliRunner included stderr in the combined output "
            f"when the command exited with code {p['exit_code']}."
        )
    if probe == "click-parameter-source":
        return "I checked for the default and command-line sources during parameter conversion."
    if probe == "pydash-sample-size":
        return (
            f"I requested {p['count']} samples from a list and a tuple of length {p['size']}. "
            "I checked the result length only."
        )
    if probe == "pydash-range-index":
        return (
            f"I searched range({p['start']}, {p['stop']}, {p['step']}) for {p['target']}, "
            f"both from the start and from index {p['from_index']}."
        )
    return f"I checked “{matrix['label']}”."


def draft_reply(matrix: Row, decision: Row) -> str:
    """A transparent editable draft. No requests or changes to a repository."""
    package, runtime = matrix["package"], matrix["python"]
    statements = []
    for version in decision["versions"]:
        v = version["version"]
        status = version["status"]
        if status == "error":
            statements.append(f"- {v} — inconclusive (setup or control error)")
            continue
        num_fail = len(version["failed"])
        total = num_fail + len(version["passed"])
        result = f"{num_fail}/{total} symptom checks failed" if num_fail else "all checks passed"
        if matrix.get("probe_id") == "jsonpath-nonmapping" and status == "partial":
            failed = {key.split("-")[0] for key in version["failed"]}
            passed = {key.split("-")[0] for key in version["passed"]}
            if len(failed) == len(passed) == 1 and failed.isdisjoint(passed):
                result = f"{next(iter(failed))} failed, {next(iter(passed))} passed"
        if not version["eligible"]:
            yanked = any(w["kind"] == "yanked" and w["version"] == v for w in decision["warnings"])
            reason = "yanked" if yanked else f"ineligible for Python {decision['target_python']}"
            result += f" ({reason}, excluded from upgrade suggestions)"
        statements.append(f"- {v} — {result}")
    measured = any(v["status"] != "error" for v in decision["versions"])
    if measured:
        lines = [
            f"Thanks for the report! I ran a focused check with {package} on Python {runtime}.",
            scope_text(matrix),
        ]
    else:
        lines = [
            f"Thanks for the report! I couldn’t verify any selected release of {package} on Python {runtime}."
        ]
    lines.extend(["", *statements, ""])
    if measured and decision["target_python"] != ".".join(runtime.split(".")[:2]):
        lines.append(
            f"I filtered upgrades for Python {decision['target_python']} using package metadata only."
        )
    if decision["candidate"]:
        lines.append(
            f"Could you try {decision['candidate']} if your environment supports it? "
            "It was the first eligible version I tested after the failure where all these checks passed."
        )
    elif decision["code"] in {"partial", "reproduced"}:
        # The technical check labels include the reporter's literal option name.
        # Keep it in the evidence, but describe the operation in a copyable reply.
        symptom = {
            "click-typed-flag": "a supplied boolean flag",
            "click-optional-value": "an option supplied without a value",
        }.get(matrix.get("probe_id"))
        detail = (
            f"The check for {symptom} failed on {decision['latest']}." if symptom else decision["detail"]
        )
        lines.extend([detail, "I’d keep this open while we investigate."])
    else:
        lines.append(decision["detail"] + " " + decision["action"])
    return "\n".join(lines)

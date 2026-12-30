"""JSON-level use cases shared by the workbench and the CLI."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
import platform

from . import __version__, preflight, report_fit, review, runner
from .claim import assess_claim
from .decision import TARGETS, assess, draft_reply, scope_text, version_tuple
from .examples import EXAMPLES
from .guard import assess_plan
from .intake import REPOSITORIES, report_text
from .planner import plan, planner_info
from .scope import measurements

ROOT = Path(__file__).resolve().parents[1]
PACKAGES = tuple(sorted(REPOSITORIES.values()))
DEFAULT_MODE = "local"


def modes() -> dict:
    info = planner_info()
    info["modes"].insert(
        1,
        {
            "id": "device",
            "engine": "Apple Foundation Models",
            "label": "Apple Intelligence",
            "available": review.available(),
            "remote": False,
            "description": "Select a check with the system language model on this Mac.",
        },
    )
    info["default"] = DEFAULT_MODE
    info["modes"].insert(
        0,
        {
            "id": "guard",
            "engine": "Evidence check",
            "label": "Evidence check",
            "available": True,
            "remote": False,
            "description": "Checks the local classifier’s choice against API signatures and reported inputs.",
        },
    )
    info["modes"].insert(
        1,
        {
            "id": "claim",
            "engine": "Claim check",
            "label": "Claim check · experimental",
            "available": True,
            "remote": False,
            "description": "Reviews the requested behavior and traces inputs with an offline model and rules.",
        },
    )
    return info


def bootstrap() -> dict:
    return {
        "version": __version__,
        "python": platform.python_version(),
        "targets": list(TARGETS),
        "packages": {name: runner.release_info(name) for name in PACKAGES},
        "catalog": runner.catalog(),
        "examples": EXAMPLES,
        "planner": modes(),
    }


def benchmark_results(dataset: str = "holdout", *, initial: bool = False) -> dict:
    """Select from recorded evaluations. Never run a model on a read request."""
    if dataset not in ("original", "holdout", "validation"):
        raise ValueError("Unknown dataset.")
    if initial:
        if dataset == "validation":
            raise ValueError("No previous snapshot for this dataset.")
        from benchmarks.history import load_archive

        return load_archive(dataset=dataset)

    from benchmarks.device import load_results

    name = "results.json" if dataset == "original" else f"{dataset}-results.json"
    path = ROOT / "benchmarks" / name
    if not path.is_file():
        raise ValueError(f"Run python -m benchmarks.run --dataset {dataset} --write.")
    return load_results(path)


def _package(data: dict) -> str | None:
    package = data.get("package")
    if package is not None and package not in PACKAGES:
        raise ValueError("Unsupported package.")
    return package


def analyze(data: dict) -> dict:
    text = report_text(data.get("report"))
    package = _package(data)
    mode = data.get("mode", DEFAULT_MODE)
    selected = next((m for m in modes()["modes"] if m["id"] == mode and m["available"]), None)
    if selected is None:
        raise ValueError("This planner is unavailable. Try the local classifier.")
    if mode == "llm" and data.get("provider_consent") is not True:
        raise ValueError("Confirm sending the report to the configured model.")
    probes = runner.catalog()
    if mode == "claim":
        proposal = assess_claim(text, probes, package=package)
    elif mode == "guard":
        proposal = assess_plan(text, probes, package=package)
    elif mode == "device":
        proposal = review.device_plan(text, probes, package=package)
    else:
        proposal = plan(text, probes, package=package, mode=mode)
    primary = report_text({**data["report"], "linked": []})
    proposal = report_fit.checked(text, primary, proposal)
    # Apply the same input check before the UI can offer an alternative.
    if mode != "claim" and data.get("review_fit") is True and not proposal.get("error_code"):
        other = report_fit.checked(text, primary, assess_claim(text, probes, package=package))
        if "ready" in {proposal["status"], other["status"]} and any(
            proposal[k] != other[k] for k in ("status", "probe_id", "params", "reported_version")
        ):
            proposal["fit_review"] = other
    return proposal


def cross_check(data: dict) -> dict:
    text = report_text(data.get("report"))
    probe, params = data.get("probe_id"), data.get("params")
    result = review.scope_review(text, probe, params, _package(data), data.get("mode", "local"))
    # A manual selection can still agree with a planner that missed this gap.
    if result["verdict"] == "covered":
        primary = report_text({**data["report"], "linked": []})
        if issue := preflight.reservation(
            text, probe, runner.validate_params(probe, params)
        ) or report_fit.review_gap(primary, probe):
            result.update(
                verdict="gap", summary=issue.reason, question=issue.question, excerpt=issue.excerpt
            )
    return result


def preview(data: dict) -> dict:
    probe_id = data.get("probe_id")
    params = runner.validate_params(probe_id, data.get("params"))
    return {"params": params, "checks": runner.preview_checks(probe_id, params)}


def pilot_check(data: dict) -> dict:
    """Use identical default releases in both study arms. Do not reveal any scored decision."""
    if data.keys() != {"probe_id", "params", "reported", "target_python"}:
        raise ValueError("Select a test, inputs and environment only.")
    result = investigate(data)
    return {"matrix": result["matrix"], "test": result["test"], "warnings": result["decision"]["warnings"]}


def fingerprint(matrix: dict) -> str:
    """Stable across wall clock and scheduling changes, sensitive to any check output."""
    compact = {k: v for k, v in matrix.items() if k not in ("duration_ms", "releases")}
    compact["releases"] = [
        {k: v for k, v in row.items() if k != "duration_ms"} for row in matrix["releases"]
    ]
    raw = json.dumps(compact, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(raw.encode()).hexdigest()


def investigate(data: dict) -> dict:
    # Reconstruct the plan from bounded fields. The executable API does not
    # accept source text, code, commands, model output or package locations.
    if data.keys() - {"probe_id", "params", "versions", "reported", "target_python"}:
        raise ValueError("Unexpected fields in the release plan.")
    if data.get("reported") is not None:
        version_tuple(data["reported"])
    if data.get("target_python") is not None and data["target_python"] not in TARGETS:
        raise ValueError("Unknown Python target.")
    probe_id = data.get("probe_id")
    params = runner.validate_params(probe_id, data.get("params"))
    matrix = runner.run_matrix(probe_id, params, data.get("versions"))
    decision = assess(matrix, data.get("reported"), data.get("target_python"))
    return {
        "schema": 1,
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "fingerprint": fingerprint(matrix),
        "matrix": matrix,
        "decision": decision,
        "scope": scope_text(matrix),
        "draft": draft_reply(matrix, decision),
        "test": runner.export_test(probe_id, params),
    }


def replay(evidence: dict) -> tuple[bool, dict]:
    """Replay an evidence export, ignoring any included code or claimed recommendation."""
    if not isinstance(evidence, dict) or type(evidence.get("schema")) is not int or evidence["schema"] != 1:
        raise ValueError("Unsupported report schema.")
    try:
        old = evidence["matrix"]
        if evidence["fingerprint"] != fingerprint(old):
            raise ValueError("The saved observations do not match their fingerprint.")
        rerun = investigate(
            {
                "probe_id": old["probe_id"],
                "params": old["params"],
                "versions": [r["version"] for r in old["releases"]],
                "reported": evidence["decision"]["reported"],
                "target_python": evidence["decision"]["target_python"],
            }
        )
        if "scope_status" in evidence:
            # This flag can only withhold advice. The measurements and their
            # eligibility are recomputed independently of the imported file.
            rerun = measurements(rerun, evidence["scope_status"])
        # Python considers True == 1 and False == 0. Compare JSON values so
        # eligibility must remain boolean while object key order is irrelevant.
        saved_decision = json.dumps(evidence["decision"], sort_keys=True, allow_nan=False)
        fresh_decision = json.dumps(rerun["decision"], sort_keys=True, allow_nan=False)
    except (KeyError, TypeError, AttributeError) as err:
        raise ValueError("This is not a complete evidence export.") from err
    matches = rerun["fingerprint"] == evidence["fingerprint"] and fresh_decision == saved_decision
    return matches, rerun


def verify_export(data: dict) -> dict:
    """Only return fresh, locally generated records to the browser."""
    same, result = replay(data)
    return {"matches": same, "evidence": result}

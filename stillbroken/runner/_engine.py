"""Compare one fixed set of checks over pinned releases with bounded parallelism."""

from __future__ import annotations

import concurrent.futures
import json
import platform
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from ._catalog import find_probe, validate_params
from ._export import describe, operation_label
from ._pins import HERE, PINS, REPEATS, dependencies, release_info, verified, wheel_dir
from ._recipes import Check, checks

_MAX_WORKERS = 4
_SLOTS = threading.BoundedSemaphore(_MAX_WORKERS)
_TIMEOUT = 8


def _invoke(probe_id: str, package: str, version: str, params: dict) -> list[dict]:
    request = {"probe_id": probe_id, "version": version, "params": params}
    with tempfile.TemporaryDirectory(prefix="release-") as directory:
        for name, tag in ((package, version), *dependencies(package, version)):
            pin = PINS[name][tag]
            data = verified(wheel_dir() / pin["filename"], pin)
            (Path(directory) / pin["filename"]).write_bytes(data)
        # No API key, user site, host working directory, shell, or report code.
        result = subprocess.run(
            [sys.executable, "-IBS", str(HERE / "_worker.py")],
            input=json.dumps(request).encode(),
            capture_output=True,
            timeout=_TIMEOUT,
            cwd=directory,
            env={"HOME": directory, "TMPDIR": directory, "TZ": "UTC", "LANG": "C.UTF-8"},
        )
    if result.returncode != 0 or len(result.stdout) > 16_384:
        raise ValueError("Worker did not complete. Check the runner environment.")
    try:
        return json.loads(result.stdout)
    except ValueError as exc:
        raise ValueError("Worker returned invalid data.") from exc


def _summarize(cases: tuple[Check, ...], observed: list[dict]) -> tuple[str, str | None, list[dict]]:
    if not isinstance(observed, list) or len(cases) != len(observed):
        raise ValueError("Incomplete worker result.")
    details = []
    for case, result in zip(cases, observed):
        if (
            not isinstance(result, dict)
            or result.get("id") != case.id
            or not isinstance(result.get("observed"), str)
            or result.get("status") not in ("pass", "fail", "error")
        ):
            raise ValueError("Invalid worker result.")
        status = result["status"]
        if status != "error" and (status == "pass") != (result["observed"] == case.expected):
            raise ValueError("Observation does not agree with check result.")
        details.append({**describe(case), "observed": result["observed"], "status": status})
    if any(row["status"] == "error" for row in details):
        return "error", "A check could not be measured reliably.", details
    if any(row["kind"] == "control" and row["status"] != "pass" for row in details):
        return "error", "A control failed. Review the environment and the test.", details
    statuses = {row["status"] for row in details if row["kind"] == "symptom"}
    if not statuses:
        raise ValueError("No symptoms measured.")
    return ("partial" if len(statuses) > 1 else statuses.pop()), None, details


def _release(probe: dict, params: dict, row: dict, cases: tuple[Check, ...]) -> dict:
    with _SLOTS:
        start = time.perf_counter()
        status, error, details = "error", None, []
        try:
            if not row["compatible"]:
                raise ValueError("Python version incompatible with this release.")
            data = _invoke(probe["id"], probe["package"], row["version"], params)
            status, error, details = _summarize(cases, data)
        except subprocess.TimeoutExpired:
            error = "Release check timed out."
        except OSError:
            error = "Unable to stage artifacts or start the release worker."
        except ValueError as exc:
            error = str(exc)
        return {
            **row,
            "status": status,
            "error": error,
            "checks": details,
            "duration_ms": round((time.perf_counter() - start) * 1000),
        }


def run_matrix(probe_id: str, params: dict, versions: list[str] | None = None) -> dict:
    """Measure one validated plan independently against each selected wheel."""
    start = time.perf_counter()
    params = validate_params(probe_id, params)
    probe = find_probe(probe_id)
    versions = probe["releases"] if versions is None else versions
    candidates = release_info(probe["package"])
    if (
        not isinstance(versions, list)
        or not 1 <= len(versions) <= len(candidates)
        or any(type(v) is not str for v in versions)
        or len(versions) != len(set(versions))
    ):
        raise ValueError("Select a nonempty list of distinct pinned versions.")
    selected = [row for row in candidates if row["version"] in versions]
    if len(selected) != len(versions):
        raise ValueError("Unsupported release for this package.")
    cases = checks(probe_id, params)
    with concurrent.futures.ThreadPoolExecutor(max_workers=_MAX_WORKERS) as pool:
        jobs = [pool.submit(_release, probe, params, row, cases) for row in selected]
        rows = [job.result() for job in jobs]
    return {
        "probe_id": probe_id,
        "package": probe["package"],
        "label": operation_label(probe, params),
        "params": params,
        "python": platform.python_version(),
        "duration_ms": round((time.perf_counter() - start) * 1000),
        "repeats": REPEATS,
        "releases": rows,
    }

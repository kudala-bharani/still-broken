"""Stage verified local artifacts, measure examples and verify portable receipts."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json
import platform
import re
import subprocess
import sys
import tempfile
import time

from ..json_input import read_object
from ..runner._engine import _MAX_WORKERS, _SLOTS, _TIMEOUT
from ..runner._pins import REPEATS, verified, wheel_dir
from .pins import EXTRA, PINS, dependencies, release_info
from .calendar_zones import artifacts
from .contract import FORMAT, digest, encode, exact_inputs, validate

_ERRORS = {
    "control": "The control failed.",
    "unstable": "Repeated runs disagreed.",
    "bounds": "The example exceeded an execution or output limit.",
    "worker": "No reliable result from the worker.",
    "unavailable": "This release lacks an API required by the check.",
}


def _invoke(package, version, spec, *, repeats):
    request = {"package": package, "version": version, "spec": spec, "repeats": repeats}
    with tempfile.TemporaryDirectory(prefix="example-") as directory:
        for name, tag in dict.fromkeys(
            ((package, version), *dependencies(package, version), *artifacts(package, spec))
        ):
            pin = PINS[name][tag]
            wheel = wheel_dir() / pin["filename"]
            if tag in EXTRA.get(name, {}) and not wheel.is_file():
                raise ValueError("Missing historical wheel. Run scripts/fetch_examples.py first.")
            data = verified(wheel, pin)
            (Path(directory) / pin["filename"]).write_bytes(data)
        job = subprocess.run(
            [sys.executable, "-IBS", "-X", "utf8", str(Path(__file__).with_name("worker.py"))],
            input=encode(request),
            capture_output=True,
            timeout=_TIMEOUT,
            cwd=directory,
            env={"HOME": directory, "TMPDIR": directory, "TZ": "UTC", "LANG": "C.UTF-8"},
        )
    if job.returncode or len(job.stdout) > 9000:
        raise ValueError(_ERRORS["worker"])
    try:
        reply = read_object(job.stdout.decode("utf-8"))
    except (UnicodeError, ValueError, RecursionError) as exc:
        raise ValueError(_ERRORS["worker"]) from exc
    if set(reply) == {"error"} and type(reply["error"]) is str:
        raise ValueError(_ERRORS.get(reply["error"], _ERRORS["worker"]))
    result = reply.get("result")
    if (
        set(reply) != {"result"}
        or type(result) is not dict
        or (
            set(result) != {"value"}
            and (set(result) != {"exception"} or type(result["exception"]) is not str)
        )
        or len(encode(result)) > 8192
    ):
        raise ValueError(_ERRORS["worker"])
    return result


def _one(package, row, spec):
    with _SLOTS:
        error = result = None
        start = time.perf_counter()
        try:
            if not row["compatible"]:
                raise ValueError("This wheel needs a different Python version.")
            # Exercise both in-process state and hash randomization / global
            # state on a fresh interpreter. Only expose an agreed observation.
            initial = _invoke(package, row["version"], spec, repeats=REPEATS - 1)
            independent = _invoke(package, row["version"], spec, repeats=1)
            if encode(initial) != encode(independent):
                raise ValueError(_ERRORS["unstable"])
            result = initial
            # The complete portable receipt must fit both the file picker and
            # the JSON envelope used to re-import it, even for heavily quoted text.
            if len(encode(encode(result).decode("utf-8"))) > (6500 if package == "click" else 10800):
                result = None
                error = _ERRORS["bounds"]
        except subprocess.TimeoutExpired:
            error = "Timed out during measurement."
        except OSError:
            error = "Could not stage the local wheel or start a worker."
        except ValueError as exc:
            error = str(exc)
        return {
            **row,
            "result": result,
            "observation_id": digest(result) if result is not None else None,
            "exact_json": json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2)
            if result is not None
            else None,
            "error": error,
            "duration_ms": round((time.perf_counter() - start) * 1000),
        }


def _selection(package: str, versions) -> list[dict]:
    rows = release_info(package, include_archive=versions is not None)
    if versions is None:
        return [row for row in rows if row["compatible"]]
    if (
        not isinstance(versions, list)
        or not 1 <= len(versions) <= len(rows)
        or any(type(v) is not str for v in versions)
    ):
        raise ValueError("Choose one or more local versions.")
    selected = [row for row in rows if row["version"] in versions]
    if len(versions) != len(selected):
        raise ValueError("Choose distinct versions from this package.")
    return selected


def _receipt(package, spec, rows):
    record = {
        "format": FORMAT,
        "package": package,
        "spec": spec,
        "python": platform.python_version(),
        "repeats": REPEATS,
        "releases": [{key: row[key] for key in ("version", "sha256", "result", "error")} for row in rows],
    }
    return {**record, "digest": digest(record)}


def _without_paths(package, spec, observation):
    # Formatting of a match's full_path has changed even when values have not.
    if package == "jsonpath-ng" and spec["operation"] == "find" and "value" in observation:
        return {
            branch: {k: v for k, v in value.items() if k != "paths"}
            for branch, value in observation["value"].items()
        }
    return observation


def run(package, spec, versions=None) -> dict:
    validate(package, spec)
    rows = _selection(package, versions)
    if not rows:
        raise ValueError("No compatible wheel. Check the Python interpreter.")
    start = time.perf_counter()
    with ThreadPoolExecutor(max_workers=_MAX_WORKERS) as pool:
        jobs = [pool.submit(_one, package, row, spec) for row in rows]
        rows = [job.result() for job in jobs]
    receipt = _receipt(package, spec, rows)
    # An explicit archive selection can have 26 releases. Retain every
    # measurement unless the receipt itself cannot be re-imported. Report
    # a bounded failure for the largest output first if the envelope fills.
    if package == "markdown" and len(rows) > 16:
        for row in sorted(rows, key=lambda r: len(encode(r["result"])), reverse=True):
            blob = encode(receipt)
            if len(blob) <= 200_000 and len(encode(blob.decode("utf-8"))) < 255_000:
                break
            if row["result"] is not None:
                row.update(result=None, observation_id=None, exact_json=None, error=_ERRORS["bounds"])
                receipt = _receipt(package, spec, rows)
    observations = [row["result"] for row in rows if row["error"] is None]
    return {
        "package": package,
        "spec": spec,
        "exact_inputs": exact_inputs(spec),
        "python": receipt["python"],
        "repeats": REPEATS,
        "releases": rows,
        "processes": 2,
        "observed": len(observations),
        "distinct": len({encode(r) for r in observations}),
        "distinct_without_paths": len({encode(_without_paths(package, spec, r)) for r in observations}),
        "duration_ms": round((time.perf_counter() - start) * 1000),
        "digest": receipt["digest"],
        "receipt": encode(receipt).decode("utf-8"),
    }


def inspect_receipt(text):
    if type(text) is not str or len(text.encode("utf-8")) > 200_000:
        raise ValueError("Choose a small example receipt.")
    obj = read_object(text)
    checksum = obj.pop("digest", None)
    if (
        set(obj) != {"format", "package", "spec", "python", "repeats", "releases"}
        or obj["format"] != FORMAT
        or checksum != digest(obj)
    ):
        raise ValueError("The receipt changed or uses a different format.")
    validate(obj["package"], obj["spec"])
    releases = obj["releases"]
    if type(releases) is not list or any(type(row) is not dict for row in releases):
        raise ValueError("The saved releases are invalid.")
    selected = _selection(obj["package"], [row.get("version") for row in releases])
    for row, pin in zip(releases, selected, strict=True):
        if (
            set(row) != {"version", "sha256", "result", "error"}
            or row["version"] != pin["version"]
            or row["sha256"] != pin["sha256"]
        ):
            raise ValueError("The release artifacts differ.")
        result, error = row["result"], row["error"]
        if result is None:
            if type(error) is not str or not 1 <= len(error) <= 256:
                raise ValueError("Missing saved observation or error.")
        elif (
            error is not None
            or type(result) is not dict
            or len(encode(result)) > 8192
            or not (
                set(result) == {"value"}
                or (set(result) == {"exception"} and type(result["exception"]) is str)
            )
        ):
            raise ValueError("Invalid saved observation.")
    if (
        type(obj["python"]) is not str
        or not re.fullmatch(r"3\.[0-9]{1,2}\.[0-9]{1,3}(?:(?:a|b|rc)\d+)?", obj["python"])
        or type(obj["repeats"]) is not int
        or obj["repeats"] != REPEATS
    ):
        raise ValueError("The saved runner is incompatible.")
    return {**obj, "digest": checksum}


def replay(text: str) -> dict:
    saved = inspect_receipt(text)
    current = run(saved["package"], saved["spec"], [row["version"] for row in saved["releases"]])
    drift = [
        a["version"]
        for a, b in zip(saved["releases"], current["releases"], strict=True)
        if a["error"] or b["error"] or encode(a["result"]) != encode(b["result"])
    ]
    return {
        **current,
        "comparison": {
            "matches": not drift,
            "changed_or_failed": drift,
            "saved_python": saved["python"],
            "saved_digest": saved["digest"],
        },
    }

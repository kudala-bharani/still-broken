"""One entry point for original calls and checked multi-step observations."""

from __future__ import annotations

import time

from . import compose, contract, evidence, experiment, isolate, regression
from .contract import Catalog, fingerprint, validate_expected
from .model import Cancelled

SCHEMA = "still-broken.observation/1"


def parse_call(text, catalog):
    try:
        return evidence.parse_call(text, catalog)
    except ValueError as error:
        try:
            program = compose.parse(text, catalog)
        except ValueError:
            raise error from None
        if not program.features:
            raise error from None
        return program.spec


def describe(spec, catalog, expected=None):
    validate_expected(expected)
    if "expression" in spec:
        program = compose.validate(spec, catalog)
        return program.call, program.symbol, program.artifact(expected) if expected else None
    return (
        contract.call_text(spec),
        catalog.validate(spec),
        regression.artifact(spec, expected) if expected else None,
    )


def _receipt(spec, expected, sides, test, verdict):
    result = experiment._receipt(spec, expected, sides, test, verdict)
    result.pop("sha256")
    result["schema"] = SCHEMA
    return {**result, "sha256": fingerprint(result)}


def inspect_receipt(receipt, before, after):
    """Receipts are untrusted data. Rebuild the program and artifact from scratch."""
    if type(receipt) is not dict or receipt.get("schema") != SCHEMA:
        return experiment.inspect_receipt(receipt, before, after)
    try:
        value = {key: item for key, item in receipt.items() if key != "sha256"}
        if (
            set(value) != {"schema", "spec", "expected", "verdict", "snapshots", "test_sha256"}
            or fingerprint(value) != receipt["sha256"]
        ):
            raise ValueError
        spec, expected = value["spec"], value["expected"]
        if type(spec) is not dict or set(spec) != {"expression"} or type(value["snapshots"]) is not list:
            raise ValueError
        if [s["digest"] for s in value["snapshots"]] != [s.digest for s in (before, after) if s]:
            raise ValueError
        _, _, test = describe(spec, Catalog(before), expected)
        if value["test_sha256"] is not None and value["test_sha256"] != (test or {}).get("sha256"):
            raise ValueError
        return spec, expected
    except (TypeError, ValueError, KeyError, RecursionError, OverflowError):
        raise ValueError(
            "The receipt, operation or source snapshots differ. Review the saved file."
        ) from None


def run(before, after, spec, expected=None, *, backend="auto", cancel=None, progress=None, timeout=6.0):
    if "expression" not in spec:
        return experiment.run(
            before,
            after,
            spec,
            expected,
            backend=backend,
            cancel=cancel,
            progress=progress,
            timeout=timeout,
        )
    start = time.monotonic()
    validate_expected(expected)
    program = compose.validate(spec, Catalog(before))
    entries = [("base", before)]
    if after:
        entries.append(("target", after))
    total = len(entries) * (experiment.REPEATS + int(expected is not None))
    probes = 0

    def measure(files, request, label):
        nonlocal probes
        if cancel and cancel():
            raise Cancelled
        if progress:
            progress(label, probes, total)
        result = isolate.run(files, request, backend=backend, timeout=timeout, cancel=cancel)
        if result["status"] == "cancelled" or cancel and cancel():
            raise Cancelled
        probes += 1
        return result

    staged = {"base": program.stage(before.files)}
    if after:
        try:
            target = compose.validate(spec, Catalog(after))
            # One exact operation, including setup, is tested on both sides.
            if (program.imports, program.steps, program.result) == (
                target.imports,
                target.steps,
                target.result,
            ):
                staged["target"] = program.stage(after.files)
        except ValueError:
            pass
    observations = {key: [] for key, _ in entries}
    for i in range(experiment.REPEATS):
        for key, _ in entries:
            if key in staged:
                response = measure(*staged[key], f"Running {key} · {i + 1}/{experiment.REPEATS}")
            else:
                response = {
                    "status": "error",
                    "detail": "The indexed call is unavailable on the comparison.",
                    "duration_ms": 0,
                    "backend": "none",
                }
            observations[key].append(response)
    sides = [
        (key, snapshot, experiment.summarize(observations[key], expected)) for key, snapshot in entries
    ]
    results = {key: side for key, _, side in sides}
    results.setdefault("target", None)
    verdict = experiment.classify(results["base"], results["target"])
    test = None
    if expected is not None and verdict != "inconclusive":
        test = program.artifact(expected)
        test["replays"] = {}
        for key, snapshot, side in sides:
            attempt = measure(*regression.trial(snapshot.files, test), f"Verifying unittest · {key}")
            status = experiment._test_status(attempt, side, expected)
            test["replays"][key] = {"result": status, "attempt": attempt}
            if status == "inconclusive":
                verdict = "inconclusive"
        test["verified"] = verdict != "inconclusive"
    if progress:
        progress("Evidence collected", probes, total)
    return {
        **results,
        "probes": probes,
        "verdict": verdict,
        "test": test,
        "receipt": _receipt(spec, expected, sides, test, verdict),
        "elapsed_ms": round((time.monotonic() - start) * 1000),
    }

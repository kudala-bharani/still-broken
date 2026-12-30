"""Repeated isolated observations and independent replay of the exported test."""

from __future__ import annotations

import time

from . import isolate, regression
from .contract import Catalog, fingerprint, format_outcome, matches, validate_expected
from .model import Cancelled

SCHEMA = "still-broken.repository/1"
REPEATS = 2


def _outcome(result):
    if result["status"] == "ok":
        item = {"status": "ok", "value": result["value"]}
    elif result["status"] == "exception":
        item = {"status": "exception", "exception": result["exception"]}
    else:
        return None
    try:
        validate_expected(item, optional=False)
    except ValueError:
        return None
    return item


def summarize(attempts, expected):
    observations = list(map(_outcome, attempts))
    recorded = len(observations) == REPEATS and all(item is not None for item in observations)
    stable = recorded and all(matches(observations[0], item) for item in observations[1:])
    outcome = observations[0] if stable else None
    if not recorded:
        detail = (
            next((row.get("detail") for row in attempts if not _outcome(row)), "") or "Missing observation."
        )
    elif not stable:
        detail = "The two runs disagreed."
    else:
        detail = format_outcome(outcome)
    return {
        "stable": stable,
        "outcome": outcome,
        "matches": matches(outcome, expected) if stable and expected is not None else None,
        "detail": detail,
        "attempts": attempts,
    }


def classify(base, target):
    if not base["stable"] or target and not target["stable"]:
        return "inconclusive"
    if target is None:
        return {True: "matched", False: "missed", None: "observed"}[base["matches"]]
    if matches(base["outcome"], target["outcome"]):
        return {True: "matched", False: "missed", None: "unchanged"}[base["matches"]]
    if target["matches"]:
        return "changed_to_expected"
    if base["matches"]:
        return "changed_away"
    return "different"


def _test_status(attempt, side, expected):
    if attempt["status"] == "ok" and attempt.get("value") is None:
        return "pass" if side["matches"] else "inconclusive"
    if attempt["status"] == "exception" and side["matches"] is False:
        want = "AssertionError"
        if expected["status"] == "ok" and side["outcome"]["status"] == "exception":
            want = side["outcome"]["exception"]
        if attempt.get("exception") == want:
            return "fail"
    return "inconclusive"


def _receipt(spec, expected, sides, test, verdict):
    # No prompts, absolute paths, source, raw reports, error output or clock
    # values. Literal inputs and outputs may be private. Export is opt-in.
    content = {
        "schema": SCHEMA,
        "spec": spec,
        "expected": expected,
        "verdict": verdict,
        "snapshots": [],
        "test_sha256": test["sha256"] if test else None,
    }
    for key, snapshot, result in sides:
        replay = test and test["replays"].get(key)
        content["snapshots"].append(
            {
                "digest": snapshot.digest,
                "outcome": result["outcome"],
                "stable": result["stable"],
                "runs": len(result["attempts"]),
                "test": replay["result"] if replay else None,
                "backend": result["attempts"][0].get("backend", "none"),
            }
        )
    return {**content, "sha256": fingerprint(content)}


def inspect_receipt(receipt, before, after):
    try:
        if type(receipt) is not dict or receipt.get("schema") != SCHEMA:
            raise ValueError
        metadata = {k: v for k, v in receipt.items() if k != "sha256"}
        if set(metadata) != {"schema", "spec", "expected", "verdict", "snapshots", "test_sha256"}:
            raise ValueError
        if fingerprint(metadata) != receipt["sha256"]:
            raise ValueError
        expected_list = [s.digest for s in (before, after) if s]
        if [s["digest"] for s in metadata["snapshots"]] != expected_list:
            raise ValueError
        Catalog(before).validate(metadata["spec"])
        validate_expected(metadata["expected"])
    except (KeyError, TypeError, ValueError, RecursionError, OverflowError):
        raise ValueError("Receipt or source snapshot differs. Check the inputs before replaying.") from None
    return receipt["spec"], receipt["expected"]


def run(before, after, spec, expected=None, *, backend="auto", cancel=None, progress=None, timeout=6.0):
    """Two fresh processes per snapshot. A change alone never establishes correctness."""
    started = time.monotonic()
    Catalog(before).validate(spec)
    validate_expected(expected)
    entries = [("base", before)]
    if after:
        entries.append(("target", after))
    recordings = {k: [] for k, _ in entries}
    total = len(entries) * (REPEATS + (expected is not None))
    done = 0

    def measure(files, request, label):
        nonlocal done
        if cancel and cancel():
            raise Cancelled
        if progress:
            progress(label, done, total)
        response = isolate.run(files, request, backend=backend, cancel=cancel, timeout=timeout)
        if response["status"] == "cancelled" or cancel and cancel():
            raise Cancelled
        done += 1
        return response

    # Interleave both snapshots. Every measurement starts with clean imports.
    eligible = True
    if after:
        try:
            Catalog(after).validate(spec)
        except ValueError:
            eligible = False
    for repeat in range(REPEATS):
        for key, snapshot in entries:
            if key == "target" and not eligible:
                response = {
                    "status": "error",
                    "detail": "The indexed call is unavailable on the comparison.",
                    "duration_ms": 0,
                    "backend": "none",
                }
            else:
                response = measure(snapshot.files, spec, f"Running {key} · {repeat + 1}/{REPEATS}")
            recordings[key].append(response)
    sides = [(key, snap, summarize(recordings[key], expected)) for key, snap in entries]
    results = {key: side for key, _, side in sides}
    results.setdefault("target", None)
    verdict = classify(**results)
    test = None
    if expected is not None and verdict != "inconclusive":
        test = regression.artifact(spec, expected)
        test["replays"] = {}
        for key, snap, side in sides:
            files, invocation = regression.trial(snap.files, test)
            attempt = measure(files, invocation, f"Verifying unittest · {key}")
            status = _test_status(attempt, side, expected)
            test["replays"][key] = {"result": status, "attempt": attempt}
            if status == "inconclusive":
                verdict = "inconclusive"
        test["verified"] = verdict != "inconclusive"
    if progress:
        progress("Evidence collected", done, total)
    receipt = _receipt(spec, expected, sides, test, verdict)
    return {
        **results,
        "verdict": verdict,
        "test": test,
        "receipt": receipt,
        "probes": done,
        "elapsed_ms": round((time.monotonic() - started) * 1000),
    }

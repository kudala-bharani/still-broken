"""Additional bounded operations for assertions about a result or a pair of calls.

Original operations and receipts continue to go through the frozen runner.
Extra grammar is declarative. Only checked, canonical expressions are replayable.
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import time

from . import checks, compose, contract, experiment, isolate, regression
from .model import Cancelled

GRAMMAR = "predicates/1"
PARSER = Path(__file__).with_name("patterns.py")
OPS = ("in", "not in", "is", "is not", "==", "!=", "<", "<=", ">", ">=")


def _require(value):
    if not value:
        raise ValueError(compose.ERROR)


def _parse(text, *, report=False):
    _require(type(text) is str and 1 <= len(text) <= (32000 if report else 8192))
    try:
        proc = subprocess.run(
            [sys.executable, "-IBS", "-X", "utf8", str(PARSER), "report" if report else "call"],
            input=text.encode(),
            capture_output=True,
            timeout=3,
            check=True,
            env={"PATH": "/usr/bin:/bin", "LANG": "C"},
        )
        _require(len(proc.stdout) <= 1 << 20)
        return (
            [json.loads(line) for line in proc.stdout.splitlines()] if report else json.loads(proc.stdout)
        )
    except (OSError, subprocess.SubprocessError, TypeError, ValueError, RecursionError, OverflowError):
        raise ValueError(compose.ERROR) from None


class Builder(compose.Builder):
    def expr(self, tree, depth=0, *, in_pair=False):
        _require(type(tree) is list and tree and type(tree[0]) is str and depth <= 8)
        tag = tree[0]
        if tag not in ("reverse", "predicate"):
            return super().expr(tree, depth, in_pair=in_pair)
        self.count += 1
        _require(self.count <= 20)
        self.features.append(tag)
        if tag == "reverse":
            _, inner = tree
            _require(depth > 0)
            step = self.expr(inner, depth + 1)
            return compose.Step(
                "reversed(" + step.display + ")", "reversed(" + self.hold(step) + ")", step.symbol
            )
        _, op, inner, raw = tree
        _require(depth == 0 and type(op) is str and op in OPS)
        value = contract.decode(raw)
        if op in ("in", "not in"):
            _require(type(value) in (tuple, list) and 1 <= len(value) <= 16)
            _require(all(type(v) in (type(None), str, float, int, bool) for v in value))
        elif op in ("is", "is not"):
            _require(type(value) in (type(None), bool))
        else:
            _require(type(value) in (str, int, float, bool, type(None)))
        suffix = f" {op} {value!r}"
        _require(len(suffix) <= 1024)
        step = self.expr(inner, depth + 1)
        return compose.Step(step.display + suffix, self.hold(step) + suffix, step.symbol)


def _spec(program):
    if set(program.features).intersection({"predicate", "reverse"}):
        return {**program.spec, "grammar": GRAMMAR}
    return program.spec


def parse_call(text, catalog):
    try:
        return checks.parse_call(text, catalog)
    except ValueError as original:
        try:
            program = Builder(catalog).lower(_parse(text))
            spec = _spec(program)
            _require(spec.get("grammar") == GRAMMAR)
            return spec
        except ValueError:
            raise original from None


def _program(spec, catalog):
    _require(type(spec) is dict and set(spec) == {"expression", "grammar"} and spec["grammar"] == GRAMMAR)
    program = Builder(catalog).lower(_parse(spec["expression"]))
    _require(spec == _spec(program))
    return program


def describe(spec, catalog, expected=None):
    if type(spec) is not dict or "grammar" not in spec:
        return checks.describe(spec, catalog, expected)
    contract.validate_expected(expected)
    program = _program(spec, catalog)
    return program.call, program.symbol, program.artifact(expected) if expected else None


def examples(text, catalog):
    try:
        rows = _parse(text, report=True)
    except ValueError:
        return []
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    seen = set()
    result = []
    for item in rows:
        try:
            program = Builder(catalog).lower(item["tree"])
            expected = item["expected"]
            start, end = item["line"], item["end"]
            _require(type(start) is int and type(end) is int and 1 <= start <= end <= len(lines))
            contract.validate_expected(expected)
            if not expected and "reverse" not in program.features and "predicate" not in program.features:
                continue
            key = program.call, contract.fingerprint(expected), item.get("failing") is True
            if key in seen:
                continue
            seen.add(key)
            # Always test editor round-tripping. Prefer existing receipt identities.
            spec = parse_call(program.call, catalog)
            evidence = "\n".join(lines[start - 1 : end])[:1200]
            result.append(
                {
                    "spec": spec,
                    "expected": expected,
                    "origin": "literal",
                    "assertion": bool(expected) and item["kind"] != "transcript",
                    **(
                        {
                            "mapping": "The same input appeared in the current and expected sessions. This check uses the labeled expected output."
                        }
                        if item["kind"] == "transcript"
                        else {}
                    ),
                    "evidence": evidence,
                    "line": start,
                    "basis": evidence if expected else "",
                    "assigned": bool(item["assigned"]),
                    "failing": item.get("failing") is True,
                }
            )
        except (TypeError, ValueError, KeyError, IndexError, RecursionError, OverflowError):
            continue
    return result


def inspect_receipt(receipt, before, after):
    if (
        type(receipt) is not dict
        or type(receipt.get("spec")) is not dict
        or "grammar" not in receipt["spec"]
    ):
        return checks.inspect_receipt(receipt, before, after)
    try:
        item = {k: v for k, v in receipt.items() if k != "sha256"}
        _require(set(item) == {"spec", "expected", "schema", "verdict", "snapshots", "test_sha256"})
        _require(item["schema"] == checks.SCHEMA and receipt["sha256"] == contract.fingerprint(item))
        _require(type(item["snapshots"]) is list)
        _require([s["digest"] for s in item["snapshots"]] == [s.digest for s in (before, after) if s])
        spec, expected = item["spec"], item["expected"]
        _, _, test = describe(spec, contract.Catalog(before), expected)
        _require(item["test_sha256"] is None or item["test_sha256"] == (test or {}).get("sha256"))
        return spec, expected
    except (TypeError, ValueError, KeyError, RecursionError, OverflowError):
        raise ValueError(
            "The receipt, operation or source snapshots differ. Review the saved file."
        ) from None


def run(before, after, spec, expected=None, *, backend="auto", cancel=None, progress=None, timeout=6.0):
    """Use the checked program on each side, including a separate unittest replay."""
    if type(spec) is not dict or "grammar" not in spec:
        return checks.run(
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
    contract.validate_expected(expected)
    program = _program(spec, contract.Catalog(before))
    entries = [("base", before)] + ([("target", after)] if after else [])
    staged = {"base": program.stage(before.files)}
    if after:
        try:
            other = _program(spec, contract.Catalog(after))
            if (program.imports, program.steps, program.result) == (
                other.imports,
                other.steps,
                other.result,
            ):
                staged["target"] = program.stage(after.files)
        except ValueError:
            pass
    total = len(entries) * (experiment.REPEATS + int(expected is not None))
    probes = 0

    def measure(files, request, label):
        nonlocal probes
        if cancel and cancel():
            raise Cancelled
        if progress:
            progress(label, probes, total)
        observed = isolate.run(files, request, backend=backend, cancel=cancel, timeout=timeout)
        if observed["status"] == "cancelled" or cancel and cancel():
            raise Cancelled
        probes += 1
        return observed

    recordings = {k: [] for k, _ in entries}
    for i in range(experiment.REPEATS):
        for k, _ in entries:
            if k in staged:
                reading = measure(*staged[k], f"Running {k} · {i + 1}/{experiment.REPEATS}")
            else:
                reading = {
                    "status": "error",
                    "detail": "The indexed call is unavailable on the comparison.",
                    "backend": "none",
                    "duration_ms": 0,
                }
            recordings[k].append(reading)
    sides = [(k, snap, experiment.summarize(recordings[k], expected)) for k, snap in entries]
    results = {k: side for k, _, side in sides}
    results.setdefault("target", None)
    verdict = experiment.classify(results["base"], results["target"])
    test = None
    if expected and verdict != "inconclusive":
        test = program.artifact(expected)
        test["replays"] = {}
        for k, snap, side in sides:
            check = measure(*regression.trial(snap.files, test), f"Verifying unittest · {k}")
            status = experiment._test_status(check, side, expected)
            test["replays"][k] = {"result": status, "attempt": check}
            if status == "inconclusive":
                verdict = status
        test["verified"] = verdict != "inconclusive"
    if progress:
        progress("Evidence collected", probes, total)
    return {
        **results,
        "verdict": verdict,
        "probes": probes,
        "test": test,
        "receipt": checks._receipt(spec, expected, sides, test, verdict),
        "elapsed_ms": round((time.monotonic() - start) * 1000),
    }

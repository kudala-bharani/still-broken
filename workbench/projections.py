"""Opt-in observations of an indexed call's return type or deepcopy behavior."""

from __future__ import annotations

from dataclasses import replace
import time

from . import checks, compose, contract, experiment, isolate, predicates, regression
from .model import Cancelled

GRAMMAR = "projection/1"


def _ours(spec):
    return type(spec) is dict and spec.get("grammar") == GRAMMAR


def _lower(tree, catalog):
    # Match the parser's data only. The editor text never enters generated code.
    match tree:
        case ["attribute", ["call", "type", [inner], kw], "__name__"] if kw == {}:
            pass
        case _:
            raise ValueError(compose.ERROR)

    copying = False
    match inner:
        case ["call", "copy.deepcopy", [call], kw] if kw == {}:
            inner, copying = call, True
    match inner:
        case ["call", name, _, _] if name not in ("type", "copy.deepcopy"):
            pass
        case ["method", _, _, _, _]:
            pass
        case _:
            raise ValueError(compose.ERROR)

    program = predicates.Builder(catalog).lower(inner)
    compose._require("attribute" not in program.features)
    protected = {"inspect", "unittest"}
    imports = program.imports
    operand, display = "reported_value", program.call
    if copying:
        protected.add("copy")
        imports = ("import copy", *imports)
        operand, display = "copy.deepcopy(reported_value)", f"copy.deepcopy({display})"
    for path in catalog.snapshot.files:
        root = path.casefold().removesuffix(".py").removesuffix("/__init__")
        compose._require(root not in protected, "The snapshot shadows a required standard library module.")
    rendered = f"type({display}).__name__"
    compose._require(len(rendered) <= 8192 and len(contract.wire(tree)) <= compose.MAX_BYTES)
    # Keep all API calls outside both the recorded operation and assertRaises.
    return replace(
        program,
        call=rendered,
        steps=(*program.steps, f"reported_value = {program.result}"),
        imports=imports,
        result=f"type({operand}).__name__",
    )


def _spec(program):
    return {"expression": program.call, "grammar": GRAMMAR}


def parse_call(text, catalog):
    if type(text) is str and len(text) <= 8192 and "__name__" in text:
        try:
            tree = predicates._parse(text)
        except ValueError:
            tree = None
        # Ordinary inputs can contain the literal "__name__".
        match tree:
            case ["attribute", _, "__name__"]:
                return _spec(_lower(tree, catalog))
    return predicates.parse_call(text, catalog)


def _program(spec, catalog):
    compose._require(_ours(spec) and set(spec) == {"expression", "grammar"})
    program = _lower(predicates._parse(spec["expression"]), catalog)
    compose._require(spec == _spec(program))
    return program


def _artifact(program, expected):
    # A failure unique to unittest setup must not verify a matching copy error.
    # Use the same guard as Program.stage, which the worker marks inconclusive.
    steps = (
        "try:",
        *("    " + step for step in program.steps),
        "except Exception as error:",
        "    raise ImportError('Could not prepare the observation') from error",
    )
    return replace(program, steps=steps).artifact(expected)


def describe(spec, catalog, expected=None):
    if not _ours(spec):
        return predicates.describe(spec, catalog, expected)
    contract.validate_expected(expected)
    program = _program(spec, catalog)
    return program.call, program.symbol, _artifact(program, expected) if expected else None


def _same_setup(program, spec, after):
    try:
        other = _program(spec, contract.Catalog(after))
    except ValueError:
        return False
    return (program.imports, program.steps, program.result) == (other.imports, other.steps, other.result)


def _receipt_side(row, snapshot, expected):
    compose._require(
        type(row) is dict and set(row) == {"digest", "outcome", "stable", "runs", "test", "backend"}
    )
    compose._require(row["digest"] == snapshot.digest and row["backend"] in (*isolate._BACKENDS, "none"))
    compose._require(type(row["runs"]) is int and row["runs"] == experiment.REPEATS)
    outcome = row["outcome"]
    contract.validate_expected(outcome)
    compose._require(row["stable"] is (outcome is not None))
    return {**row, "matches": contract.matches(outcome, expected) if expected else None}


def inspect_receipt(receipt, before, after):
    if type(receipt) is not dict or not _ours(receipt.get("spec")):
        return predicates.inspect_receipt(receipt, before, after)
    try:
        item = {k: v for k, v in receipt.items() if k != "sha256"}
        compose._require(set(item) == {"spec", "expected", "schema", "verdict", "snapshots", "test_sha256"})
        compose._require(
            item["schema"] == checks.SCHEMA and receipt["sha256"] == contract.fingerprint(item)
        )
        spec, expected = item["spec"], item["expected"]
        contract.validate_expected(expected)
        program = _program(spec, contract.Catalog(before))
        rows = item["snapshots"]
        compose._require(type(rows) is list)
        snapshots = [before, after] if after else [before]
        sides = [_receipt_side(row, snap, expected) for row, snap in zip(rows, snapshots, strict=True)]
        if after and sides[1]["stable"]:
            compose._require(_same_setup(program, spec, after))
        verdict = experiment.classify(sides[0], sides[1] if after else None)
        if expected and verdict != "inconclusive":
            compose._require(item["test_sha256"] == _artifact(program, expected)["sha256"])
            for side in sides:
                if side["test"] == "inconclusive":
                    verdict = "inconclusive"
                else:
                    compose._require(side["test"] == ("pass" if side["matches"] else "fail"))
        else:
            compose._require(item["test_sha256"] is None and all(row["test"] is None for row in rows))
        compose._require(item["verdict"] == verdict)
        return spec, expected
    except (TypeError, ValueError, KeyError, RecursionError, OverflowError):
        raise ValueError(
            "The receipt, operation or source snapshots differ. Review the saved file."
        ) from None


def run(before, after, spec, expected=None, *, backend="auto", cancel=None, progress=None, timeout=6.0):
    if not _ours(spec):
        return predicates.run(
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
    if after and _same_setup(program, spec, after):
        try:
            staged["target"] = program.stage(after.files)
        except ValueError:
            pass  # A generated name can collide on one side of a comparison.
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

    recordings = {key: [] for key, _ in entries}
    for i in range(experiment.REPEATS):
        for key, _ in entries:
            if key in staged:
                reading = measure(*staged[key], f"Running {key} · {i + 1}/{experiment.REPEATS}")
            else:
                reading = {
                    "status": "error",
                    "detail": "The indexed call is unavailable on the comparison.",
                    "backend": "none",
                    "duration_ms": 0,
                }
            recordings[key].append(reading)
    sides = [(key, snap, experiment.summarize(recordings[key], expected)) for key, snap in entries]
    results = {key: side for key, _, side in sides}
    results.setdefault("target", None)
    verdict = experiment.classify(results["base"], results["target"])
    test = None
    if expected and verdict != "inconclusive":
        test = _artifact(program, expected)
        test["replays"] = {}
        for key, snap, side in sides:
            check = measure(*regression.trial(snap.files, test), f"Verifying unittest · {key}")
            status = experiment._test_status(check, side, expected)
            test["replays"][key] = {"result": status, "attempt": check}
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

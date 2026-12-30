"""Checked display lines and non-None results, layered over the frozen grammars."""

from __future__ import annotations

from dataclasses import replace
import time

from . import checks, compose, contract, experiment, isolate, predicates, probe_worker, projections
from .model import Cancelled
from .regression import trial

GRAMMAR = "returns/1"

# The argument is evaluated before display() begins. Its exception can be
# recorded, while conversion failures invalidate both the probe and the replay.
# Reject a str subclass that returns itself and could override splitlines().
_DISPLAY = (
    "def display(value):",
    "    try:",
    "        rendered = str(value)",
    f"        if type(rendered) is not str or len(rendered) > {probe_worker.RESULT_BYTES}:",
    "            raise ValueError('Unsupported rendered text')",
    "        lines = rendered.splitlines()",
    f"        if len(lines) > {probe_worker.MAX_ITEMS}:",
    "            raise ValueError('Too many lines')",
    "        return lines",
    "    except Exception as error:",
    "        raise ImportError('Could not display the return value') from error",
)


def _ours(spec):
    return type(spec) is dict and spec.get("grammar") == GRAMMAR


def _lower(tree, catalog):
    """Only consume the bounded parser's data. Leave other expressions to their original grammar."""
    match tree:
        case ["method", ["view", "str", [kind, *_] as inner], "splitlines", [], kw] if kw == {}:
            compose._require(kind in ("call", "method"))
            mode = "lines"
        case ["predicate", "is not", ["call", _, _, _] as inner, None]:
            mode = "non_none"
        case _:
            return None
    builder = predicates.Builder(catalog)
    program = builder.lower(inner)
    steps, result, features = program.steps, program.result, program.features
    if program.symbol["kind"] == "function" and not features:
        # Verify identity and bind arguments before the observed call in both
        # the worker and the exported unittest. No nested evaluation here.
        ((fn, _),) = builder.imports.values()
        module, name = program.symbol["module"], program.symbol["name"]
        steps = (
            f"if not inspect.isfunction({fn})"
            f" or ({fn}.__module__, {fn}.__name__) != {(module, name)!r}:",
            "    raise TypeError('Expected the indexed function')",
            *steps,
        )
        features = ("direct",)
    elif mode == "non_none":
        return None
    else:
        # A constructor, method or compound input may fail during setup.
        compose._require("attribute" not in features)
        steps = (*steps, f"reported_value = {result}")
        result = "reported_value"

    if mode == "lines":
        steps = (*steps, *_DISPLAY)
        call, result = f"str({program.call}).splitlines()", f"display({result})"
    else:
        call, result = f"{program.call} is not None", f"{result} is not None"
    for path in catalog.snapshot.files:
        root = path.casefold().removesuffix(".py").removesuffix("/__init__")
        compose._require(
            root not in ("inspect", "unittest"), "The snapshot shadows a required standard library module."
        )
    compose._require(len(call) <= 8192 and len(contract.wire(tree)) <= compose.MAX_BYTES)
    return replace(program, call=call, steps=steps, result=result, features=(*features, mode))


def parse_call(text, catalog):
    if type(text) is str and len(text) <= 8192 and (
        "splitlines" in text or "not" in text and "None" in text
    ):
        try:
            tree = predicates._parse(text)
        except ValueError:
            tree = None
        if program := _lower(tree, catalog):
            return {**program.spec, "grammar": GRAMMAR}
    return projections.parse_call(text, catalog)


def _validate(program, value, *, observed=False):
    contract.validate_expected(value)
    if value is None:
        return
    if "lines" in program.features:
        if observed and "direct" in program.features and value["status"] == "exception":
            return
        lines = value.get("value")
        compose._require(
            type(lines) is list
            and all(type(line) is str and (not line or line.splitlines() == [line]) for line in lines),
            "Enter a list of displayed lines, without their line endings.",
        )
    else:
        compose._require(
            value["status"] == "exception" or type(value["value"]) is bool,
            "Enter true, false or the exception raised by the call.",
        )


def _program(spec, catalog, expected=None):
    compose._require(_ours(spec) and set(spec) == {"expression", "grammar"})
    program = _lower(predicates._parse(spec["expression"]), catalog)
    compose._require(program is not None and spec["expression"] == program.call)
    _validate(program, expected)
    return program


def describe(spec, catalog, expected=None):
    if not _ours(spec):
        return projections.describe(spec, catalog, expected)
    program = _program(spec, catalog, expected)
    return program.call, program.symbol, projections._artifact(program, expected) if expected else None


def _target(program, spec, after):
    try:
        other = _program(spec, contract.Catalog(after))
        if program.symbol["kind"] == other.symbol["kind"] and (
            program.imports,
            program.steps,
            program.result,
        ) == (other.imports, other.steps, other.result):
            return program.stage(after.files)
    except ValueError:
        pass
    return None


def inspect_receipt(receipt, before, after):
    if type(receipt) is not dict or not _ours(receipt.get("spec")):
        return projections.inspect_receipt(receipt, before, after)
    try:
        item = {k: v for k, v in receipt.items() if k != "sha256"}
        compose._require(set(item) == {"spec", "expected", "schema", "verdict", "snapshots", "test_sha256"})
        compose._require(
            item["schema"] == checks.SCHEMA and receipt["sha256"] == contract.fingerprint(item)
        )
        spec, expected = item["spec"], item["expected"]
        program = _program(spec, contract.Catalog(before), expected)
        rows = item["snapshots"]
        compose._require(type(rows) is list)
        snapshots = [before, after] if after else [before]
        sides = []
        for row, snap in zip(rows, snapshots, strict=True):
            side = projections._receipt_side(row, snap, expected)
            _validate(program, side["outcome"], observed=True)
            sides.append(side)
        if after and sides[1]["stable"]:
            compose._require(_target(program, spec, after) is not None)
        verdict = experiment.classify(sides[0], sides[1] if after else None)
        if expected and verdict != "inconclusive":
            compose._require(item["test_sha256"] == projections._artifact(program, expected)["sha256"])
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
        return projections.run(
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
    program = _program(spec, contract.Catalog(before), expected)
    entries = [("base", before, program.stage(before.files))]
    if after:
        entries.append(("target", after, _target(program, spec, after)))
    total = len(entries) * (experiment.REPEATS + int(expected is not None))
    probes = 0

    def measure(stage, label):
        nonlocal probes
        if cancel and cancel():
            raise Cancelled
        if progress:
            progress(label, probes, total)
        response = isolate.run(*stage, backend=backend, cancel=cancel, timeout=timeout)
        if response["status"] == "cancelled" or cancel and cancel():
            raise Cancelled
        probes += 1
        return response

    readings = {key: [] for key, _, _ in entries}
    for n in range(1, experiment.REPEATS + 1):
        for key, _, stage in entries:
            if stage:
                row = measure(stage, f"Running {key} · {n}/{experiment.REPEATS}")
                try:
                    _validate(program, experiment._outcome(row), observed=True)
                except ValueError:
                    row = {
                        "status": "error",
                        "detail": probe_worker.UNSUPPORTED,
                        "backend": row.get("backend", "none"),
                        "duration_ms": row.get("duration_ms", 0),
                    }
            else:
                row = {
                    "status": "error",
                    "detail": "The indexed call is unavailable on the comparison.",
                    "backend": "none",
                    "duration_ms": 0,
                }
            readings[key].append(row)
    sides = [(key, snap, experiment.summarize(readings[key], expected)) for key, snap, _ in entries]
    base, target = sides[0][2], sides[1][2] if after else None
    verdict = experiment.classify(base, target)
    test = None
    if expected and verdict != "inconclusive":
        test = projections._artifact(program, expected)
        test["replays"] = {}
        for key, snap, side in sides:
            check = measure(trial(snap.files, test), f"Verifying unittest · {key}")
            status = experiment._test_status(check, side, expected)
            test["replays"][key] = {"result": status, "attempt": check}
            if status == "inconclusive":
                verdict = status
        test["verified"] = verdict != "inconclusive"
    if progress:
        progress("Evidence collected", probes, total)
    return {
        "base": base,
        "target": target,
        "verdict": verdict,
        "probes": probes,
        "test": test,
        "receipt": checks._receipt(spec, expected, sides, test, verdict),
        "elapsed_ms": round((time.monotonic() - start) * 1000),
    }

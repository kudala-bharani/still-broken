"""Attach a report's requested observation to an independently selected operation.

Both the product and matched tool adapters pass through refine(). The parser
cannot see a comparison snapshot, worker output or proposed answer.
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import time

from stillbroken.intake import report_text

from . import bindings, contract, guide, investigator, projections
from .model import Cancelled

PLANNER_VERSION = "repo-v4"
Library = investigator.Library
candidates = investigator.candidates
_PARSER = Path(__file__).with_name("claims.py")
_METHODS = {
    "identity": "The report describes a lossless round trip. Confirm that every character should match the original input.",
    "intermediate": "The report uses this value in a later operation. Its final expectation may belong to that step, so this check only observes the intermediate value.",
    "printed": "The report prints this result. Compare the requested display as text. The Python return type remains open.",
    "verbatim": "The report labels this block as the expected output. Check the Python type before running.",
    "copy": "The report deep-copies this return value. Check the class of the copy only. Matching class names cannot prove that nested values or object identities are correct.",
    "typename": "The example prints the class name and labels an expected type. Matching a name does not establish full type compatibility.",
    "first": "The example prints item zero. Check the selected input and the first item only.",
    "str": "The example prints a string conversion for this input.",
    "list": "The example materializes a list for this input.",
    "len": "The example checks the size of the result for this input.",
}
_PROJECTIONS = {
    "printed": "str({})",
    "copy": "type(copy.deepcopy({})).__name__",
    "typename": "type({}).__name__",
    "first": "{}[0]",
    "str": "str({})",
    "list": "list({})",
    "len": "len({})",
}
_INVALID = (ValueError, TypeError, KeyError, RecursionError, OverflowError, UnicodeError)


def _read(text, source, call, row):
    line = row["line"]
    has_expected = row["expected"] is not None
    if not source.typed or len(call) > 8192 or row.get("assertion") or type(line) is not int:
        return None
    if has_expected and (row["basis"] or "").lstrip().startswith("assert "):
        return None
    raw = text.replace("\r\n", "\n").replace("\r", "\n")
    request = [raw, source.typed, call, line, has_expected, source.blocked]
    try:
        worker = subprocess.run(
            [sys.executable, "-IBS", "-X", "utf8", str(_PARSER)],
            input=json.dumps(request, ensure_ascii=False).encode(),
            capture_output=True,
            timeout=3,
            check=True,
            env={"LANG": "C", "PATH": "/usr/bin:/bin"},
        )
        obj = json.loads(worker.stdout)
        if type(obj) is not dict or set(obj) != {"method", "basis", "expected"}:
            return None
        method, basis, expected = obj["method"], obj["basis"], obj["expected"]
        if (
            method not in _METHODS
            or type(basis) is not str
            or not 0 < len(basis.strip()) <= len(basis) <= 600
            or basis not in raw
        ):
            return None
        if has_expected != (method == "intermediate") or (
            method == "intermediate" and expected is not None
        ):
            return None
        contract.validate_expected(expected, optional=True)
        return obj
    except (OSError, subprocess.SubprocessError, *_INVALID):
        return None


def refine(row, text, catalog, *, source=None):
    """Preserve the selected call. Validate a fixed wrapper and any exact quote afresh."""
    if not row:
        return row
    source = source or bindings.inspect(text)
    call = guide._name(row["spec"])
    result = _read(text, source, call, row)
    if not result:
        return row
    try:
        method = result["method"]
        spec = row["spec"]
        if method in _PROJECTIONS:
            spec = projections.parse_call(_PROJECTIONS[method].format(call), catalog)
        expected = result["expected"]
        rewritten, symbol, _ = projections.describe(spec, catalog, expected)
        _, original, _ = projections.describe(row["spec"], catalog)
        if (
            contract.qualified(symbol) != contract.qualified(original)
            or projections.parse_call(rewritten, catalog) != spec
        ):
            return row
        metadata = {k: symbol[k] for k in ("signature", "path", "line", "end")}
        metadata["name"] = contract.qualified(symbol)
        return dict(
            row,
            spec=spec,
            call=rewritten,
            expected=expected,
            basis=result["basis"],
            mapping=_METHODS[method],
            symbol=metadata,
        )
    except _INVALID:
        return row


def investigate(snapshot, report, *, model=None, cancel=None, progress=None):
    """Plan first. Check the report's final operation without another model turn."""
    started = time.monotonic()
    result = investigator.investigate(snapshot, report, model=model, cancel=cancel, progress=progress)
    result["version"] = PLANNER_VERSION
    if not result["plan"] and not result["alternatives"]:
        return result
    text = report_text(report)
    source = bindings.inspect(text)
    catalog = contract.Catalog(snapshot)

    def review(row):
        if cancel and cancel():
            raise Cancelled
        return refine(row, text, catalog, source=source)

    original = result["plan"]
    result["plan"] = plan = review(original)
    result["alternatives"] = [review(row) for row in result["alternatives"]]
    if plan is not original:
        result["events"] = [
            event for event in result["events"] if event["stage"] not in ("evidence", "review", "mapping")
        ]
        result["events"].extend(
            [
                {"stage": "mapping", "detail": plan["mapping"]},
                {
                    "stage": "evidence",
                    "detail": "Compare the expectation with the quoted report."
                    if plan["expected"]
                    else "This observation has no assumed outcome.",
                },
                {"stage": "review", "detail": "Review the call before running it."},
            ]
        )
    result["elapsed_ms"] = round((time.monotonic() - started) * 1000)
    return result

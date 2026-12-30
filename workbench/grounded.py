"""Report-backed regression drafts for the local repository lab.

The original planner selects a grounded input. A separate parser links that
input to a requested output without seeing the model's answer, source code,
or observations. The host then revalidates every operation and literal. A
reviewer still approves the actual code before either revision runs.
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import time

from stillbroken.intake import report_text

from . import bindings, check_privacy, contract, guided, observations, result_review
from .model import Cancelled

PLANNER_VERSION = "repo-v5"
_PARSER = Path(__file__).with_name("report_links.py")
_INVALID = (ValueError, TypeError, KeyError, OverflowError, UnicodeError, RecursionError, IndexError)
_METHODS = {
    "display": "Compare the displayed lines in order. This checks internal whitespace and blank lines. It ignores line endings and one final line break.",
    "contrast": "The working and failing examples differ by one list or tuple. This check uses the failing input and compares the working display. Confirm they should match. Line endings and one final line break are ignored.",
    "parse": "The report says these inputs should parse. Check only that this call returns a value other than None. This does not verify the structure it returns.",
    "method": "The report prints a final method call. Check its returned text for this input. Intermediate object fields remain unchecked.",
    "position": "The loop has one displayed answer per input. The selected argument and result occupy the same position.",
    "transcript": "The report shows this call and its result under an expected heading.",
    "arrow": "The input on the left of the arrow matches this argument. Check the value on the right, including its type.",
    "empty": "The report names an empty result and specifies its Python type.",
    "words": "One listed result preserves the selected input’s exact words and characters apart from separators. Confirm the pairing.",
    "correction": "Use the requested correction. The reporter explicitly disputes a different result.",
    "block": "The expected block contains a complete Python literal. Check the type and the entire value.",
    "verbatim": "Compare the text inside the expected block, preserving indentation. The fence does not imply a final newline.",
    "statement": "The report explicitly requests this result. Check the type and the input before running.",
}
_SCOPE = {"display": "lines", "contrast": "lines", "parse": "non_none", "method": "sql"}
_OPEN = {
    "conflict": "The report gives conflicting results. Choose the intended behavior before making an assertion.",
    "ambiguous": "The expected section leaves room for more than one answer. Confirm the intended result.",
    "downstream": "Another operation uses this result. The report may describe that later step.",
    "multiple": "The report contains different inputs. I could not link an exact result to this one.",
    "disputed": "The report disputes a quoted result. Confirm the intended behavior before making an assertion.",
}


def _bounded(text, typed, rows):
    if not typed or len(text) > 32000 or any(len(call) > 8192 for call, _ in rows):
        return None
    packet = json.dumps([text, typed, rows], ensure_ascii=False).encode()
    if len(packet) > 900000:
        return None
    try:
        job = subprocess.run(
            [sys.executable, "-IBS", "-X", "utf8", str(_PARSER)],
            input=packet,
            capture_output=True,
            timeout=3,
            check=True,
            env={"PATH": "/usr/bin:/bin", "LANG": "C"},
        )
        data = json.loads(job.stdout)
        if (
            type(data) is dict
            and set(data) == {"answers", "contrast"}
            and type(data["answers"]) is list
            and len(rows) == len(data["answers"])
        ):
            return data
    except (OSError, subprocess.SubprocessError, *_INVALID):
        pass
    return None


def _input(row, catalog):
    _, symbol, _ = observations.describe(row["spec"], catalog)
    names = contract.names(symbol)
    return row["call"], names


def _operation(row, answer, catalog):
    observe = answer["observe"]
    kwargs = answer["kwargs"]
    if observe != _SCOPE.get(answer["method"], "same") or observe != "sql" and kwargs is not None:
        raise ValueError
    call = row["call"]
    if observe == "lines":
        call = f"str({call}).splitlines()"
    elif observe == "non_none":
        call = f"{call} is not None"
    elif observe == "sql":
        if (
            type(kwargs) is not dict
            or set(kwargs) - {"dialect"}
            or not all(type(v) is str for v in kwargs.values())
        ):
            raise ValueError
        call = f"{call}.sql({contract.arguments({'kwargs': kwargs})})"
    elif observe != "same":
        raise ValueError
    spec = row["spec"] if observe == "same" else observations.parse_call(call, catalog)
    expected = answer["expected"]
    contract.validate_expected(expected, optional=False)
    check_privacy.operation(spec, expected)
    canonical, symbol, _ = observations.describe(spec, catalog, expected)
    if observe == "sql":
        # A final method becomes the displayed symbol. Its receiver is the
        # original checked operation, with no regeneration or argument edits.
        if symbol["kind"] != "method" or symbol["name"] != "sql" or canonical != call:
            raise ValueError
    elif contract.qualified(symbol) != row["symbol"]["name"]:
        raise ValueError
    if observations.parse_call(canonical, catalog) != spec:
        raise ValueError
    metadata = {key: symbol[key] for key in ("signature", "path", "line", "end")}
    return canonical, spec, dict(metadata, name=contract.qualified(symbol))


def _confirm(row, answer, text, catalog):
    if set(answer) != {"line", "end", "label", "method", "expected", "observe", "kwargs"}:
        raise ValueError
    lines = text.split("\n")
    label, start, end = answer["label"], answer["line"], answer["end"]
    if not all(type(i) is int for i in (label, start, end)) or not 0 < label <= start <= end <= len(
        lines
    ):
        raise ValueError
    quote = "\n".join(lines[start - 1 : end])
    if not quote.strip() or len(quote) > 5000:
        raise ValueError
    method = answer["method"]
    message = _METHODS[method]
    call, spec, symbol = _operation(row, answer, catalog)
    return dict(
        row,
        symbol=symbol,
        call=call,
        spec=spec,
        expected=answer["expected"],
        basis=quote,
        mapping=message,
        result_source={
            "line": start,
            "end": end,
            "label": label,
            "method": method,
            "observation": answer["observe"],
        },
    )


def _contrast(source, text, catalog):
    call = source["input"]
    if set(call) != {"target", "args", "kwargs"}:
        raise ValueError
    try:
        spec = catalog.from_call(call)
    except ValueError:
        alias, sep, name = call["target"].partition(".")
        if not sep or len(alias) != 1 or "." in name or not name.startswith(alias):
            raise
        spec = catalog.from_call(dict(call, target=name))
    n = source["line"]
    lines = text.split("\n")
    if type(n) is not int or not 1 <= n <= len(lines) or not lines[n - 1].strip():
        raise ValueError
    rendered, symbol, _ = observations.describe(spec, catalog)
    if source["answer"]["method"] != "contrast":
        raise ValueError
    row = {
        "spec": spec,
        "call": rendered,
        "line": n,
        "origin": "example",
        "evidence": lines[n - 1],
        "basis": "",
        "expected": None,
        "symbol": {
            **{k: symbol[k] for k in ("signature", "path", "line", "end")},
            "name": contract.qualified(symbol),
        },
    }
    return _confirm(row, source["answer"], text, catalog)


def _leave_open(row, state):
    if state not in _OPEN:
        return row
    result = dict(row, expected=None, basis="", mapping=_OPEN[state])
    result.pop("result_source", None)
    return result


def _review(row, finding, text, catalog):
    state = finding.get("state")
    prior = row["expected"]
    if state == "linked":
        candidate = _confirm(row, finding["answer"], text, catalog)
        if not prior or contract.matches(prior, candidate["expected"]):
            # Preserve an exact assertion in preference to an inferred display.
            return row if prior and row["spec"] != candidate["spec"] else candidate
        if candidate["result_source"]["method"] == "correction":
            _, denied = result_review._read(text, row["call"])
            if any(contract.matches(prior, item) for item in denied):
                return candidate
        return _leave_open(row, "conflict")
    if state in {"conflict", "ambiguous", "disputed"} or not prior:
        return _leave_open(row, state)
    return row


def refine(result, snapshot, text, *, cancel=None):
    """Add independently bound expectations to a versioned investigation."""
    if cancel and cancel():
        raise Cancelled
    catalog = contract.Catalog(snapshot)
    rows = ([result["plan"]] if result["plan"] else []) + result["alternatives"]
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    source = bindings.inspect(text)
    report = None
    if not source.blocked:
        try:
            report = _bounded(text, source.typed, [_input(row, catalog) for row in rows])
        except _INVALID:
            pass
    updated = []
    for i, row in enumerate(rows):
        if cancel and cancel():
            raise Cancelled
        try:
            checked = _review(row, report["answers"][i], text, catalog) if report else row
        except (*_INVALID, AttributeError):
            checked = row
        if checked["expected"]:
            _, disputed = result_review._read(text, checked["call"])
            if any(contract.matches(checked["expected"], item) for item in disputed):
                checked = _leave_open(checked, "disputed")
        updated.append(checked)
    value = dict(result, version=PLANNER_VERSION)
    plan = updated.pop(0) if result["plan"] else None
    if not rows and report and report["contrast"]:
        try:
            plan = _contrast(report["contrast"], text, catalog)
            value["route"] = "fallback"
        except _INVALID:
            pass
    value.update(plan=plan, alternatives=updated)
    if plan and plan is not result["plan"]:
        value.update(reason=None, question=None)
        value["events"] = [
            e for e in result["events"] if e["stage"] not in ("evidence", "review", "mapping", "abstain")
        ]
        detail = (
            "Review the requested result against its source."
            if plan["expected"]
            else "The expected result is open. This check observes behavior."
        )
        value["events"].extend(
            [
                {"stage": "mapping", "detail": plan["mapping"]},
                {"stage": "evidence", "detail": detail},
                {"stage": "review", "detail": "Review the call before running it."},
            ]
        )
    return value


def investigate(snapshot, report, *, model=None, cancel=None, progress=None):
    start = time.monotonic()
    result = guided.investigate(snapshot, report, model=model, cancel=cancel, progress=progress)
    value = refine(result, snapshot, report_text(report), cancel=cancel)
    if cancel and cancel():
        raise Cancelled
    value["elapsed_ms"] = round((time.monotonic() - start) * 1000)
    return value

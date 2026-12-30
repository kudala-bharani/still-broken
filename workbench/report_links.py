"""Determine whether an issue states an answer to a particular question.

A disposable parser, deliberately independent of the local model, the checkout
and both runs. Nothing in a report is imported, compiled to bytecode or evaluated.
"""

from __future__ import annotations

import ast
import json
from pathlib import Path
import re
import resource
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workbench import contract, expressions
from workbench.report_blocks import Document, clean
from workbench.report_examples import View, examples, path
from workbench.report_values import _render, links

_INVALID = (SyntaxError, TypeError, ValueError, OverflowError, UnicodeError, RecursionError, IndexError)


def _adjacent(doc, item, labels):
    if item.start <= 1:
        return False
    for n in range(item.start - 2, max(0, item.start - 6), -1):
        if doc.lines[n - 1].strip():
            return clean(doc.lines[n - 1]).strip(" :").casefold() in labels
    return False


def _data(node):
    """Only public calls with fully literal arguments can become fallback input."""
    if not isinstance(node, ast.Call):
        raise ValueError
    target = path(node.func)
    if not target or any(k.startswith("_") for k in target.split(".")):
        raise ValueError
    args, kwargs = expressions._arguments(node, {})
    if not expressions._size_ok([args, kwargs]):
        raise ValueError
    return dict(target=target, args=args, kwargs=kwargs)


def _contrast(doc, items):
    """A working list example beside its failing tuple equivalent, or vice versa.

    Require every other argument to match, no conflicting results, and exactly
    one change of container around identical ordered literal elements.
    """
    if len(items) != 2 or doc.expected or doc.statements or doc.unsettled:
        return None
    working = [e for e in items if _adjacent(doc, e, {"good", "works", "working", "expected"})]
    failing = [e for e in items if _adjacent(doc, e, {"bad", "fails", "broken", "actual"})]
    if len(working) != 1 or len(failing) != 1:
        return None
    good, bad = working[0], failing[0]
    if not good.printed or not bad.printed or good.assigned or bad.assigned:
        return None
    sample = doc.transcript(good)
    error = doc.transcript(bad)
    if not sample or not error or not re.search(r"\b\w*Error\b", error.content):
        return None
    try:
        a, b = _data(good.expr), _data(bad.expr)
    except ValueError:
        return None
    if (
        a["target"] != b["target"]
        or len(a["args"]) != len(b["args"])
        or list(a["kwargs"]) != list(b["kwargs"])
    ):
        return None
    left = [*a["args"], *a["kwargs"].values()]
    right = [*b["args"], *b["kwargs"].values()]
    diff = [(x, y) for x, y in zip(left, right) if contract.wire(x) != contract.wire(y)]
    if len(diff) != 1:
        return None
    x, y = diff[0]
    if isinstance(y, list):
        x, y = y, x
    if not isinstance(x, list) or contract.wire({"$kind": "tuple", "items": x}) != contract.wire(y):
        return None
    for hit in _render(doc, sample, "contrast"):
        return {"input": b, "line": bad.line, "answer": hit.packet()}
    return None


def _choose(doc, items, call, names):
    if doc.unsettled:
        return {"state": "disputed"}
    view = View(items, call, names)
    if not view.exact and not view.outlets:
        return {"state": "unmatched"}
    hits = list(links(view, doc))
    if doc.unclear:
        return {"state": "ambiguous"}
    if not hits and any(
        len(re.findall(r"(?i)\b(?:should|must) (?:return|give|be|raise|produce)\b", line)) > 1
        for n, line in enumerate(doc.lines, 1)
        if n not in doc.fenced
    ):
        return {"state": "conflict"}
    if not hits:
        if view.outlets:
            return {"state": "downstream"}
        return {"state": "multiple" if view.other else "unresolved"}
    chosen = hits[0]
    for rival in hits[1:]:
        if (
            chosen.observe != rival.observe
            or chosen.kwargs != rival.kwargs
            or not contract.matches(chosen.expected, rival.expected)
        ):
            return {"state": "conflict"}
    if len(doc.quote(chosen.span)) > 5000:
        return {"state": "unresolved"}
    return {"state": "linked", "answer": chosen.packet()}


def resolve(text, typed, rows):
    if not typed or len(typed) > 32000 or len(text) > 32000 or len(rows) > 5:
        return None
    doc = Document(text)
    items = list(examples(typed))
    answers = []
    for call, names in rows:
        try:
            answers.append(_choose(doc, items, call, names))
        except _INVALID:
            answers.append({"state": "unresolved"})
    return {"answers": answers, "contrast": _contrast(doc, items) if not rows else None}


if __name__ == "__main__":
    resource.setrlimit(resource.RLIMIT_CPU, (2, 2))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    if sys.platform.startswith("linux"):
        resource.setrlimit(resource.RLIMIT_AS, (256 << 20, 256 << 20))
    try:
        result = resolve(*json.loads(sys.stdin.buffer.read(900001)))
        print(json.dumps(result, allow_nan=False))
    except (*_INVALID, KeyError, MemoryError):
        print("null")

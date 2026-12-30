"""Disposable syntax reader for the evidence planner.

The parent provides only a report, its masked code and current call spellings.
The only output is source positions, typed candidates and vetoes. Never execute
a statement, import a project, read an expectation from a model or see a run.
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

from workbench import answer_evidence as answers, contract, report_inputs
from workbench.report_blocks import Document
from workbench.report_examples import _same, path
from workbench.report_links import _choose

_FAILED = (
    ValueError,
    SyntaxError,
    TypeError,
    KeyError,
    AttributeError,
    RecursionError,
    UnicodeError,
    OverflowError,
    MemoryError,
    IndexError,
)


def _downstream(expr, names, items, doc):
    """Never confuse the result with what a later computation prints."""
    for item in items:
        other = item.expr
        if _same(other, expr, names):
            continue
        if not any(_same(inner, expr, names) for inner in ast.walk(other) if type(inner) is type(expr)):
            continue
        if (
            isinstance(other, ast.Compare)
            and not item.printed
            and not item.assigned
            and re.match(r"^\s*(?:>>> )?assert\b", doc.lines[item.line - 1])
        ):
            continue
        if isinstance(other, ast.Call) and path(other.func).split(".")[-1].startswith("assert"):
            continue
        if (
            isinstance(other, ast.Call)
            and path(other.func) in ("repr", "ascii")
            and (len(other.args) == 1 and not other.keywords and _same(other.args[0], expr, names))
        ):
            continue
        return True
    return False


def _incomplete(doc, spans):
    for span in spans:
        if span.style == "fence":
            for m in re.finditer(r"(?m)^\s*>>> .+\n", span.content):
                rest = re.split(r"(?m)^\s*>>> ", span.content[m.end() :], 1)[0]
                if re.search(r"\n[ \t]*\n[^\n]", rest):
                    return True
    return False


def _guard(doc, spans):
    if answers.disputed(doc, spans) or _incomplete(doc, spans):
        return "ambiguous"
    if any(answers.is_message(doc, s.label) for s in (*spans, *doc.statements)):
        return "exception"
    return None


def _pack(entry, hit, select):
    return dict(call=entry.call, line=entry.item.line, end=entry.item.end, answer=hit, select=select)


def _proposals(doc, spans, inputs, items, guard):
    # Do not use a second parser to evade a contradictory or incomplete answer.
    if guard in ("ambiguous", "downstream"):
        return
    if not inputs and not items and guard is None:
        yield from answers.identity(doc)
    for entry in inputs:
        # A second invocation with an unbound argument is still a competing
        # input, even though it cannot be offered as a proposal.
        if any(
            isinstance(other.expr, ast.Call)
            and isinstance(entry.value, ast.Call)
            and path(other.expr.func) == path(entry.value.func)
            and path(entry.value.func)
            and all(other is not candidate.item for candidate in inputs)
            for other in items
        ):
            continue
        if _downstream(entry.value, set(), items, doc):
            continue
        if entry.inline and re.search(
            r"(?i)\b(?:solution|fix|instead use|used to|workaround|alternative|unrelated|compare with|ignore)\b",
            doc.lines[entry.item.line - 1],
        ):
            continue
        checks = []
        for finding in answers.find(doc, entry, spans, inputs):
            answer = finding.link.packet()
            if guard == "exception" and answer["expected"]["status"] != "exception":
                continue
            simultaneous = any(p.item.line == entry.item.line and p.call != entry.call for p in inputs)
            checks.append(_pack(entry, answer, finding.select or (simultaneous and entry.inline)))
        # The earlier reader already handles explicit arrows, tables and
        # assertion comments. Let it operate on this newly supported syntax.
        name = path(entry.value.func) if isinstance(entry.value, ast.Call) else ""
        if (
            not checks
            and name
            and entry.presentation != "print"
            and entry.item.position is None
            and not guard
        ):
            result = _choose(doc, items, entry.call, [name])
            if result["state"] == "linked" and result["answer"]["observe"] == "same":
                checks.append(_pack(entry, result["answer"], False))
        if checks:
            yield from checks
        elif not guard and not entry.inline and not entry.item.assigned and not entry.item.position:
            yield _pack(entry, None, False)


def _unique(rows):
    found = {}
    conflict = set()
    for row in rows:
        key = row["call"]
        prior = found.get(key)
        if prior is None or prior["answer"] is None:
            found[key] = row
            continue
        a, b = prior["answer"], row["answer"]
        if b is None:
            continue
        if a["method"] == "highlight" and b["method"] == "statement" and a["line"] == b["line"]:
            continue
        if a["observe"] != b["observe"] or not contract.matches(a["expected"], b["expected"]):
            conflict.add(key)
        elif prior["select"] and not row["select"]:
            found[key] = row
    return [item for name, item in found.items() if name not in conflict][:32]


def resolve(text, typed, blocked, rows):
    if (
        not typed
        or len(typed) > 32000
        or len(text) > 32000
        or len(rows) > 5
        or text.count("\n") != typed.count("\n")
    ):
        return
    doc = Document(text)
    spans = list(answers.sections(doc))
    guard = _guard(doc, spans)
    inputs, items = report_inputs.collect(typed, doc)
    if items.unresolved:
        guard = "downstream"
    veto = []
    for call, names in rows:
        try:
            node = ast.parse(call, mode="eval").body
            veto.append("downstream" if _downstream(node, set(names), items, doc) else guard)
        except _FAILED:
            veto.append("ambiguous")
    proposed = [] if blocked else _unique(_proposals(doc, spans, inputs, items, guard))
    return dict(veto=veto, proposals=proposed)


if __name__ == "__main__":
    resource.setrlimit(resource.RLIMIT_CPU, (2, 2))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    if sys.platform == "linux":
        resource.setrlimit(resource.RLIMIT_AS, (256 << 20, 256 << 20))
    try:
        result = resolve(*json.loads(sys.stdin.buffer.read(900001)))
        data = json.dumps(result, allow_nan=False)
        print(data if len(data) <= 900000 else "null")
    except _FAILED:
        print("null")

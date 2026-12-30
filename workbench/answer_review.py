"""Keep mistaken or withdrawn examples out of the live editor.

Applies after the locked planner. May remove a proposal or leave the result
open, never write a replacement based on actual behavior. This is separate
from the first-attempt measurements and optional citation lookup.
"""

from __future__ import annotations

import re
import time

from stillbroken.intake import report_text
from . import assertion_flow, claim_planner, contract, evidence, evidence_planner, grounded, tools

PLANNER_VERSION = claim_planner.PLANNER_VERSION + "-review"
_MARK = re.compile(r"`([^`\n]{1,768})`")
_WITHDRAWN = re.compile(
    r"(?i)\b(?:ignore|disregard|forget|discard|retract|withdraw)\s+"
    r"(?:it|that|this|them|(?:my|our|the|that|this|those)\s+(?:(?:old|previous|above|earlier|first|last)\s+)?"
    r"(?:assertion|example|claim|answer|result|test|request|expectation|output)s?)\b"
    r"|\b(?:take (?:it|that) back|scratch that|"
    r"(?:that|assertion|example|test|answer) is no longer (?:valid|correct|expected)|"
    r"wrong (?:branch|input|dataset|example|assertion|profile|environment)|left in by mistake)\b"
)
_SUPERSEDED = re.compile(
    r"(?i)\b(?:old|earlier|previous|deprecated|outdated|historical|superseded)\s+"
    r"(?:test|branch|version|contract|expectation|behavior|behaviour|assertion|example)\b"
)
_REJECT = re.compile(
    r"(?i)\b(?:get away from|move away from|must (?:now )?differ|distinguishable from|"
    r"no longer|reject(?:ed|ing)?|needs? to change|replace (?:that|this|it)|"
    r"should (?:now )?be different|out of date|doesn['’]t apply|isn['’]t correct)\b"
)
_CURRENT = re.compile(
    r"(?i)\b(?:got|seeing|observed|actually|currently|current|actual|erroneous|unexpected|"
    r"broken|incorrect|now|wrong|instead (?:i|we) (?:see|get))"
    r"(?:\s+(?:return|value|output|result|text|string|answer|comes?|gets?|shows?|gives?|"
    r"returns?|prints?|produces?|is|was|equals?|as|out|me|the|a|an)){0,6}[\s:*=-]*$"
)
_POSITIVE = re.compile(
    r"(?i)\b(?:desired|intended|required|expect(?:s|ed|ation)?|should|must|correct|"
    r"want(?:ed)?|reference (?:result|output)|expected behaviour)\b|预期|期待|应该"
)
_CAUTION = "This example appears to have been withdrawn. Confirm the intended behavior before adding an assertion."
_OBSERVED = "The proposed answer may be the observed bug. Confirm the requested value or exception."


def _current(row):
    """Check only literals directly introduced by a current-result cue."""
    citation = row.get("basis") or ""
    if not _CURRENT.search(citation[:140].split("`")[0]) and not re.search(
        r"(?i)\b(?:got|seeing|observed|actually|currently|current|actual|erroneous|unexpected|now|incorrect|broken|wrong|instead)\b",
        citation,
    ):
        return False
    n = 0
    for item in _MARK.finditer(citation[:5000]):
        prefix = citation[max(0, item.start() - 140) : item.start()]
        if not _CURRENT.search(prefix):
            continue
        n += 1
        if n > 4:
            return True
        try:
            parsed = evidence.parse_literal(item[1].strip())
        except ValueError:
            continue
        if contract.matches(row["expected"], dict(status="ok", value=parsed)):
            return True
    return False


def _narrative(text):
    """A string inside a code sample is not the reporter retracting an example."""
    lines = []
    fence = None
    for line in text.splitlines():
        if fence:
            if line.strip() == fence:
                fence = None
        elif match := re.match(r"^\s*(`{3,}|~{3,})", line):
            fence = match[1]
        elif not line.lstrip().startswith((">>>", "...")):
            lines.append(_MARK.sub(" ", line))
    return "\n".join(lines)


def _corrected_assertion(text, row):
    # A reporter can replace an earlier input with a fully written assertion.
    # Retain only the literal, exact match after the last retraction.
    basis = row.get("basis") or ""
    if row["expected"]["status"] != "ok" or not re.search(
        r"(?i)\b(?:corrected|replacement|actually|updated)\b", basis
    ):
        return False
    assertion = "`assert " + row["call"] + " == " + contract.format_outcome(row["expected"]) + "`"
    at = text.rfind(assertion)
    if at < 0 or assertion not in basis:
        return False
    return bool(
        _WITHDRAWN.search(_narrative(text[:at]))
        and not _WITHDRAWN.search(_narrative(text[at + len(assertion) :]))
    )


def _problem(text, row):
    if not row.get("expected"):
        return None
    source = row.get("result_source") or {}
    method = source.get("method")
    prose = _narrative(text)
    # Preserve an explicitly corrected assertion already checked as a correction.
    if method != "correction" and (
        _WITHDRAWN.search(prose) or (_SUPERSEDED.search(prose) and _REJECT.search(prose))
    ):
        if not _corrected_assertion(text, row):
            return _CAUTION
    if method == "repl":
        # A bare transcript under a title describing a problem is evidence
        # of current behavior until a positive label connects the answer.
        lines = text.split("\n")
        label = source.get("label")
        if (
            type(label) is not int
            or not 1 <= label <= len(lines)
            or not _POSITIVE.search(lines[label - 1])
        ):
            return _OBSERVED
    if method in {"wording", "statement", "quoted_claim", None} and _current(row):
        return _OBSERVED


def protect(result, report):
    value = assertion_flow.protect(result, report)
    text = report_text(
        {k: evidence_planner._visible(report[k]) for k in ("title", "body") if k in report}
    )

    def screen(row):
        if row and (message := _problem(text, row)):
            return dict(grounded._leave_open(row, "disputed"), mapping=message)
        return row

    plan = screen(value["plan"])
    others = [screen(r) for r in value["alternatives"]]
    output = dict(value, version=PLANNER_VERSION, plan=plan, alternatives=others)
    if plan is not value["plan"]:
        events = [
            e
            for e in value["events"]
            if e["stage"] not in ("mapping", "evidence", "expectation", "review", "validate")
        ]
        events.extend(
            [
                dict(stage="mapping", detail=plan["mapping"]),
                dict(stage="review", detail="Enter the requested result or run an observation only."),
            ]
        )
        output["events"] = events
        output.pop("draft", None)
        output.pop("suggestion", None)
    return output


def investigate(snapshot, report, *, model=None, cancel=None, progress=None):
    start = time.monotonic()

    def advance(label, step, total):
        if progress and step < total:
            progress(label, step, total + 1)

    raw = claim_planner.investigate(snapshot, report, model=model, cancel=cancel, progress=advance)
    evidence_planner._cancel(cancel)
    if progress:
        progress("Checking example setup and corrections", tools.MAX_STEPS + 6, tools.MAX_STEPS + 7)
    value = protect(raw, report)
    evidence_planner._cancel(cancel)
    if progress:
        progress("Preparing the review", tools.MAX_STEPS + 7, tools.MAX_STEPS + 7)
    value["elapsed_ms"] = round(1000 * (time.monotonic() - start))
    return value

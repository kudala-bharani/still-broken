"""Live draft review, kept separate from the immutable benchmark readers.

A Python assertion can document a bug, a failing expectation or a passing
control. Read the surrounding section and the reporter's qualifications
before offering its value as the answer. Never consult a worker result here.
"""

from __future__ import annotations

import re
import time

from stillbroken.intake import report_text
from . import (
    agent,
    answer_review as review,
    assertion_flow,
    claim_planner,
    evidence_planner as reader,
    grounded,
    result_citations,
    tools,
)

PLANNER_VERSION = review.PLANNER_VERSION + ".1"
# Short, explicit retractions can target a figure rather than an assertion.
# A software problem named "wrong input" isn't a retraction of an example.
_WITHDRAW = re.compile(
    r"(?i)\b(?:disregard|ignore|discard|withdraw|retract|forget|strike|do not use|don['’]t use)\s+"
    r"(?:(?:the|that|this|my|our|any|those|these|first|last|above|old|earlier|previous|original|"
    r"former|claimed|suggested|proposed|expected|target|return|quoted|desired|supplied|reported)\s+){0,6}"
    r"(?:number|figure|amount|answer|value|expectation|result|output|assertion|exception|example|test|"
    r"comparison|claim|mapping|requirement|string|literal|snippet|prediction|target)s?\b"
    r"|\b(?:(?:that|this|my|our)\s+(?:previous|earlier|expected|proposed)?\s*|the\s+(?:proposed|expected)\s+)"
    r"(?:number|figure|answer|value|expectation|"
    r"assertion|example|result|output|test)\s+(?:is|was|has been|should be)\s+"
    r"(?:wrong|outdated|withdrawn|ignored|retracted|discarded|a mistake)\b"
)
_PROBLEM_TITLE = re.compile(r"(?i)\bwrong (?:branch|input|dataset|profile|environment)\b")
_CURRENT = re.compile(
    r"(?i)^\s*(?:(?:what (?:i|we) (?:get|see|observe)|what (?:actually )?happens|"
    r"(?:observed|actual|current|existing|incorrect|broken|erroneous|unexpected|wrong|"
    r"outdated|obsolete|historical|legacy|rejected|old|previous)"
    r"(?:\s*\([^)\n]{1,60}\))?(?:\s+(?:behaviou?r|output|value|result|answer|assertion|test|"
    r"response|return|contract|example|implementation|version|specification|expectation))*)"
    r"(?:\s*\([^)\n]{1,60}\))?\s*[:.=-]*\s*)$"
)
_TARGET = re.compile(
    r"(?i)^(?:wanted|expected|desired|required|intended|correct|updated|replacement|"
    r"what (?:i|we) expect|what should happen)\b"
)
_AS_IS = re.compile(
    r"(?i)\b(?:currently|actually|at present|today|right now|as of now|still)\s+"
    r"(?:(?:we|i|it|this|the (?:code|test|function|method))\s+)?"
    r"(?:see|sees|get|gets|return|returns|receive|receives|observe|observes|prints?|produces?|gives?)\b"
    r"|\b(?:we|i)\s+(?:see|get|receive|observe|obtained|received)\b"
)
_FENCE = re.compile(r"^\s*(`{3,}|~{3,})")
_ASSERT = re.compile(r"\b(?:assert|assertEqual|assertIs|assertTrue|assertFalse|assertRaises|raises)\b")
_ACTUAL_ASSERT = re.compile(
    r"(?i)\b(?:pass(?:es)? (?:today|right now|on the (?:buggy|broken|old) version)|"
    r"(?:this|it|the (?:test|assertion|assert)) (?:currently |already )?passes|"
    r"current(?:ly)? (?:passes|succeeds|behaviou?r|result|output)|"
    r"(?:captures?|demonstrates?|shows?|records?|pins?) (?:the )?(?:current|incorrect|wrong|actual|broken) "
    r"(?:behaviou?r|output|result|value|answer)|"
    r"(?:assertion|test|example) (?:is|was) (?:wrong|outdated|withdrawn|a mistake))\b"
)
_ORDINAL = re.compile(
    r"(?i)\b(?:the |only |our )?(first|second|third|fourth|last)\s+"
    r"(?:(?:one|assertion|test|check|call|example|case)\s+)?"
    r"(?:(?:is|keeps|still|currently|actually|now)\s+)?(?:fails?|failing|broken)\b"
)
_CUE = "This assertion describes existing or obsolete behavior. Confirm the desired result before testing it."


def _section(lines, index):
    """Find the closest heading within this example, never a preceding fence."""
    opening = None
    boundary = 0
    for pos, line in enumerate(lines[:index]):
        match = _FENCE.match(line)
        if not match:
            continue
        if opening is None:
            opening = (pos, match[1])
        elif line.strip() == opening[1]:
            opening = None
            boundary = pos + 1
    # A comment inside the same code example can provide a nearer heading.
    start = opening[0] if opening else index
    if opening:
        for line in reversed(lines[max(start + 1, index - 12) : index]):
            if line.lstrip().startswith("#"):
                if tag := _label(line):
                    return tag
    for raw in reversed(lines[max(boundary, start - 6) : start]):
        if tag := _label(raw):
            return tag
    return None


def _label(raw):
    label = raw.strip().strip(" #>*_-").strip()
    if _TARGET.search(label):
        return "target"
    if _CURRENT.fullmatch(label) or _ACTUAL_ASSERT.search(label):
        return "current"
    return None


def _observation(row, lines):
    source = row.get("result_source") or {}
    method = source.get("method")
    n = source.get("line", row.get("line"))
    if type(n) is not int or not 0 < n <= len(lines):
        return False
    quote = row.get("basis") or ""
    if method in {None, "statement", "wording", "quoted_claim"}:
        # A current-result cue must be adjacent to the quoted value and
        # match its Python type. Preserve the original quote in the UI.
        marked = _AS_IS.sub("observed", quote)
        if marked != quote and review._current(dict(row, basis=marked)):
            return True
    # A heading above the input mustn't override a separately cited result.
    if method not in (None, "equality", "assertion") or not _ASSERT.search(quote):
        return False
    line = lines[n - 1]
    prefix = line.split("`assert ", 1)[0] if "`assert " in line else ""
    if _ACTUAL_ASSERT.search(prefix) or _CURRENT.fullmatch(prefix.strip(" #*_")):
        return True
    if " # " in line and _ACTUAL_ASSERT.search(line.rsplit(" # ", 1)[1]):
        return True
    return _section(lines, n - 1) == "current"


def _problem(row, text, prose, lines):
    if not row or not row.get("expected"):
        return None
    reason = review._problem(text, row)
    if reason:
        return reason
    if _WITHDRAW.search(prose):
        if not review._corrected_assertion(text, row):
            return review._CAUTION
    if _observation(row, lines):
        return _CUE
    return None


def _preferred(prose, rows):
    """An explicit ordinal can disambiguate multiple standalone assertions."""
    if len(rows) < 2 or not all(
        r
        and r["expected"]
        and not r.get("result_source")
        and re.match(r"^\s*assert\s+", r.get("basis") or "")
        for r in rows
    ):
        return None
    positions = sorted(r["line"] for r in rows)
    if len(set(positions)) != len(rows) or positions[-1] - positions[0] != len(rows) - 1:
        return None
    hits = list(_ORDINAL.finditer(prose))
    if len(hits) != 1:
        return None
    order = {"first": 0, "second": 1, "third": 2, "fourth": 3, "last": len(rows) - 1}
    i = order[hits[0][1].lower()]
    if i >= len(rows):
        return None
    return next(r for r in rows if r["line"] == positions[i])


def protect(raw, report):
    value = assertion_flow.protect(raw, report)
    fields = {k: reader._visible(report[k]) for k in ("title", "body") if k in report}
    # Preserve whitespace and line numbering. The title can describe the
    # application's wrong input without withdrawing the data in the body.
    if fields.get("body") and "title" in fields:
        fields["title"] = _PROBLEM_TITLE.sub("invalid input", fields["title"])
    text = report_text(fields)
    prose = review._narrative(text)
    lines = text.split("\n")

    def screen(row):
        if reason := _problem(row, text, prose, lines):
            return dict(grounded._leave_open(row, "disputed"), mapping=reason)
        return row

    plan = screen(value["plan"])
    others = [screen(r) for r in value["alternatives"]]
    prior = raw["plan"]
    dropped = bool(prior and prior.get("expected") and not (plan and plan.get("expected")))
    usage = value["usage"].copy()
    if dropped:
        usage["dropped_expectations"] = usage.get("dropped_expectations", 0) + 1
    # A multi-example clarification can be answered by an explicit statement
    # such as “only the second assertion fails”. Never override setup vetoes.
    choices = [plan, *others] if plan else others
    which = (
        not plan
        and value.get("reason") == "context"
        and (value.get("question") or "").startswith("Which of the examples shows the problem?")
    )
    complete = len(choices) == len(re.findall(r"(?m)^[ \t]*assert[ \t]+", text))
    selected = _preferred(prose, choices) if (plan or which) and complete else None
    if selected and selected is not plan:
        others = [r for r in choices if r is not selected]
        plan = dict(
            selected,
            mapping="The report identifies this assertion as the one that fails. Confirm the example and its expected result.",
        )
    output = dict(value, version=PLANNER_VERSION, plan=plan, alternatives=others, usage=usage)
    if plan is not value["plan"]:
        output.update(reason=None, question=None)
        remove = {"mapping", "evidence", "expectation", "review", "validate", "compose", "abstain"}
        events = [e for e in value["events"] if e["stage"] not in remove]
        events.extend(
            [
                dict(stage="mapping", detail=plan["mapping"]),
                dict(
                    stage="review",
                    detail="Review the cited assertion before running it."
                    if plan["expected"]
                    else "Enter the requested result or run an observation only.",
                ),
            ]
        )
        output["events"] = events
        output.pop("draft", None)
        output.pop("suggestion", None)
    return output


def refine(raw, snapshot, report, *, model=None, deadline=None, cancel=None):
    """Apply the two editorial checks to one unmodified v9 trace."""
    if deadline is None:
        deadline = time.monotonic() + agent.MAX_SECONDS
    value = protect(raw, report)
    if not value["plan"] or value["plan"].get("expected"):
        return value
    text = report_text({k: reader._visible(report[k]) for k in ("title", "body") if k in report})
    result = result_citations.refine(value, snapshot, text, model=model, deadline=deadline, cancel=cancel)
    return protect(result, report) if result["plan"] is not value["plan"] else result


def investigate(snapshot, report, *, model=None, cancel=None, progress=None):
    start = time.monotonic()

    def advance(label, step, total):
        if progress and step < total:
            progress(label, step, total + 1)

    raw = claim_planner.investigate(snapshot, report, model=model, cancel=cancel, progress=advance)
    reader._cancel(cancel)
    if progress:
        progress("Checking example setup and corrections", tools.MAX_STEPS + 6, tools.MAX_STEPS + 7)
    value = refine(raw, snapshot, report, model=model, cancel=cancel, deadline=start + agent.MAX_SECONDS)
    reader._cancel(cancel)
    if progress:
        progress("Preparing the review", tools.MAX_STEPS + 7, tools.MAX_STEPS + 7)
    value["elapsed_ms"] = round(1000 * (time.monotonic() - start))
    return value

"""Opt-in draft for a reported iterable count. Never execute a report or its loop.

The only reconstruction is len(list(public_function(one_literal))). The input
comes from an isolated literal reader. The output transcript, if present, can
veto the draft but cannot supply an argument or the expected count.
"""

from __future__ import annotations

import keyword
import re

from stillbroken.intake import report_text

from . import answer_clauses, check_privacy, contract, evidence, observations, paired_language, probe_worker

_NAME = r"[A-Za-z][A-Za-z0-9_]{0,79}"
_PATH = rf"{_NAME}(?:\.{_NAME}){{0,6}}"
_IMPORT = re.compile(rf"(?:from ({_PATH}) )?import ({_PATH})(?: as ({_NAME}))?")
_BIND = re.compile(rf"({_NAME})[ \t]*=[ \t]*((?:'''|\"\"\").*)")
_LOOP = re.compile(rf"for ({_NAME}) in ({_PATH})\(({_NAME})\):")
_FENCE = re.compile(r"(```|~~~)(?:py|python|python[23]|pycon)?", re.I)
_NUMBER = r"(?:0|[1-9][0-9]{0,2})"
_COUNT = re.compile(
    rf"(?:(?P<context>[a-z _-]{{1,180}}) \()?"
    rf"(?:(?:I|we) )?got (?P<actual>{_NUMBER})(?: (?P<unit>[a-z_]+))?, "
    rf"(?:(?:I|we) )?expected (?P<want>{_NUMBER})(?: (?!with\b)(?P<repeat>[a-z_]+))?"
    rf"(?: with (?P<inner>{_NUMBER}) (?P<field>[a-z_]+))?(?(context)\))\.?",
    re.I | re.ASCII,
)
_DOUBT = re.compile(
    r"(?i)\b(?:not|never|no|incorrect|wrong|control|baseline|example only|unrelated|"
    r"another|other|previous|old|stale|withdraw|ignore|instead|discard|correction|amend|alternative|"
    r"reversed|swapped|maybe|perhaps|unsure|unclear|mistaken|counting|if|unless|either|per|each|"
    r"filtered|unique|distinct|subsets?|duplicates?|qualified|estimated|approximate|hypothetical|"
    r"expected|actual|got|want|must|should|would|could|might|only|at least|at most|or)\b"
)


def _require(condition):
    if not condition:
        raise ValueError


def _claim(lines, first, last, has_title):
    """One affirmative contrast. Do not borrow goals from another example."""
    prose = [(i, line.strip()) for i, line in enumerate(lines) if not first <= i <= last and line.strip()]
    [(at, claim)] = [(i, match) for i, line in prose if (match := _COUNT.fullmatch(line))]
    context = re.sub(r"(?i) than (?:it|they) should$", "", claim["context"] or "")
    for i, line in prose:
        if i == at:
            continue
        if i == 0 and has_title:
            _require(re.fullmatch(r"[a-zA-Z _-]{1,120}", line))
        else:
            # A short question about the author's own understanding can follow
            # the requirement. A competing answer or a qualified goal cannot.
            _require(i > at and re.fullmatch(r"(?i)(?:or )?(?:am I|are we) [a-z ]{1,50}\?", line))
            line = re.sub(r"(?i)^or ", "", line)
        _require(not _DOUBT.search(line))
    narrative = "\n".join(line for _, line in prose)
    _require(not answer_clauses._UNRELIABLE.search(narrative) and not paired_language.caution(narrative))
    _require(not _DOUBT.search(context))
    actual, desired = int(claim["actual"]), int(claim["want"])
    _require(actual != desired and max(actual, desired) <= probe_worker.MAX_ITEMS)
    # Require the counting unit here or in a directional phrase just before it.
    unit = claim["unit"]
    if context:
        direction = re.search(r"\b(more|fewer|too many|too few) (?:[a-z]+ ){0,2}([a-z_]+)$", context, re.I)
        _require(direction and (direction[1].lower() in ("more", "too many")) == (actual > desired))
        _require(not unit or unit.lower() == direction[2].lower())
        unit = direction[2]
    _require(unit and unit.lower().endswith("s"))
    unit = unit.lower()
    if claim["repeat"]:
        forms = {unit}
        if desired == 1:
            forms.add(unit[:-3] + "y" if unit.endswith("ies") else unit[:-1])
        _require(claim["repeat"].lower() in forms)
    _require(not claim["inner"] or desired > 0)
    return at, claim, unit


def _printed(body, item):
    """Only display the loop variable or its public fields, including legacy print syntax."""
    match = re.fullmatch(r"[ \t]+print(?:\(([^()]+)\)| ([^()]+))", body)
    _require(match)
    parts = (match[1] or match[2]).split(",")
    _require(1 <= len(parts) <= 4)
    fields = []
    for part in parts:
        read = re.fullmatch(rf"{re.escape(item)}(?:\.({_NAME}))?", part.strip())
        _require(read and not keyword.iskeyword(read[1] or ""))
        fields.append(read[1] or "")
    _require(len(set(fields)) == len(fields))
    return fields


def _transcript(tail, actual, fields):
    if not tail:
        return
    marker, *rows = tail
    _require(marker in ("...", "Output:", "Actual output:") and len(rows) == actual and len(fields) == 2)
    values = []
    for row in rows:
        match = re.fullmatch(r"([a-zA-Z][a-zA-Z0-9_.-]{0,120}) (\[.*\])", row)
        _require(match and not keyword.iskeyword(match[1]))
        values.append(match[2])
    data = evidence.parse_literal("[" + ", ".join(values) + "]")
    _require(type(data) is list and len(data) == actual and all(type(v) is list for v in data))


def _example(lines, first, last, claim, unit):
    positions = iter(i for i in range(first + 1, last) if lines[i].strip())
    start = next(positions)
    if lines[start].strip() in (">>", ">>>"):
        start = next(positions)
    imported = _IMPORT.fullmatch(lines[start])
    _require(imported)
    module, name, alias = imported.groups()
    bind = next(positions)
    assignment = _BIND.fullmatch(lines[bind])
    _require(assignment)
    variable, opening = assignment.groups()
    quote = opening[:3]
    close = next(i for i in positions if quote in lines[i])
    source = "\n".join([opening, *lines[bind + 1 : close + 1]])
    _require(len(source) <= 4096 and source.count(quote) == 2 and source.endswith(quote))

    loop = _LOOP.fullmatch(lines[next(positions)])
    _require(loop and loop[3] == variable)
    item, caller, _ = loop.groups()
    if module:
        _require("." not in name and caller == (alias or name))
        target = f"{module}.{name}"
    else:
        owner, _, member = caller.rpartition(".")
        _require(owner == (alias or name))
        target = f"{name}.{member}"
    names = {caller.split(".")[0], item, variable}
    _require(len(names) == 3 and not names.intersection({"print", "len", "list"}))
    _require(not any(map(keyword.iskeyword, names)))
    end = next(positions)
    fields = _printed(lines[end], item)
    labels = {field.lower() for field in fields}
    _require(unit not in labels and (not claim["field"] or claim["field"].lower() in labels))
    _transcript([lines[i] for i in positions], int(claim["actual"]), fields)
    value = evidence.parse_literal(source)
    _require(type(value) is str and value.strip())
    check_privacy.text(value)
    return start, end, target, value


def propose(snapshot, report):
    """Return one reviewable, line-cited count suggestion, or None on any ambiguity."""
    try:
        text = check_privacy.text(report_text(report)).replace("\r\n", "\n").replace("\r", "\n")
        lines = text.split("\n")
        _require(not report.get("linked") and len(lines) <= 200 and max(map(len, lines)) <= 2048)
        first, last = [i for i, line in enumerate(lines) if line.lstrip().startswith(("```", "~~~"))]
        fence = _FENCE.fullmatch(lines[first].strip())
        _require(fence and lines[last].strip() == fence[1])
        at, claim, unit = _claim(lines, first, last, bool(report.get("title", "").strip()))
        start, end, target, value = _example(lines, first, last, claim, unit)
        catalog = contract.Catalog(snapshot)
        symbol = catalog.resolve(target)
        _require(symbol["kind"] == "function" and symbol["name"].split("_")[-1].lower() == unit)
        call = f"len(list({target}({value!r})))"
        spec = observations.parse_call(call, catalog)
        expected = {"status": "ok", "value": int(claim["want"])}
        check_privacy.operation(spec, expected)
        canonical, bound, preview = observations.describe(spec, catalog, expected)
        _require(preview and canonical == call and bound == symbol)
        return {
            "call": call,
            "literal": claim["want"],
            "line": start + 1,
            "end": end + 1,
            "goal_line": at + 1,
            "evidence": "\n".join(lines[start : end + 1]),
            "goal": lines[at],
        }
    except (ValueError, StopIteration, KeyError, TypeError, RecursionError, OverflowError):
        return None

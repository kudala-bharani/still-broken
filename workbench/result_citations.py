"""Bind unambiguous result statements to an already selected Python call.

This final pass handles quotations with explicit return types, a labelled
result variable, single-row expected/actual tables, exception contracts and
verbatim stdout. The model can confirm or reject a fully quoted example. It
never writes Python, changes arguments or chooses an observed value.
"""

from __future__ import annotations

import re
import time

from . import (
    answer_clauses as clauses,
    claim_planner,
    contract,
    evidence_planner as reader,
    grounded,
    observations,
    paired_language as language,
    paired_planner as paired,
    result_review,
    semantic_planner as semantic,
    tools,
)

_TYPED = re.compile(
    r"(?i:\b(?:required|expected|intended|desired|correct)\s+(?:return(?:ed)?\s+)?(?:value|result|output)"
    r"\s*(?:is|must be|should be|:|=)\s*(?:an? |the )?"
    r"(string|bytes|integer|float|list|tuple|boolean|dictionary)\s+)"
    r"`([^`]{1,768})`(?:[.!]?\s*$|[ ,]+and (?:stdout|the console) (?:must|should)|\.(?:\s|$))"
)
_RAISE = re.compile(
    r"(?i:\b(?:is (?:supposed|expected|required|meant) to|needs? to|ought to|must|should)"
    r"\s+(?:raise|throw|signal)\s+(?:an?\s+)?)"
    r"`([A-Z][a-zA-Z0-9]{0,60}(?:Error|Exception))`[.!]?$"
)
_STDOUT = re.compile(
    r"(?i)^[ #*]*(?:expected|desired|correct|intended)\s+(?:stdout|console output|printed (?:text|output))"
    r"(?:,? with (?:one|two|an?|[1-9]) (?:empty|blank) (?:line|row)s?(?: between [^`?:]{1,66})?)?"
    r"[.*: ]*$"
)
_VARIABLE = re.compile(r"^\s*([A-Za-z]\w{0,60})\s*=(?!=)\s*")
_TABLE_NAMES = {"actual", "observed", "current", "got", "expected", "desired", "required", "wanted"}
_WANTED = {"expected", "desired", "required", "wanted"}
_DENY = re.compile(
    r"(?i)\b(?:shouldn['’]t|isn['’]t|can['’]t|don['’]t|not|unless|instead|maybe|might|unclear|if|"
    r"should we|could we|deprecated|old|historical|obsolete|example only|previously|withdrawn|or|either|alternative|"
    r"downstream|different call|unrelated)\b|\?|~~"
)


def _cells(line):
    return [s.strip() for s in line.strip().strip("|").split("|")]


def _table(lines, i):
    if i + 2 >= len(lines) or "|" not in lines[i]:
        return
    header = [part.lower().strip("* ") for part in _cells(lines[i])]
    if len(header) != 2 or not set(header) <= _TABLE_NAMES or sum(h in _WANTED for h in header) != 1:
        return
    separators = _cells(lines[i + 1])
    data = _cells(lines[i + 2])
    if (
        len(data) != 2
        or len(separators) != 2
        or not all(re.fullmatch(r":?-{3,}:?", s) for s in separators)
    ):
        return
    if i + 3 < len(lines) and "|" in lines[i + 3]:
        return
    cells = [re.fullmatch(r"`([^`]{1,500})`", s) for s in data]
    if not all(cells):
        return
    values = [clauses._literal(c[1], "") for c in cells]
    if contract.matches(*values):
        return
    which = next(j for j, h in enumerate(header) if h in _WANTED)
    return clauses.Quote(i + 3, i + 3, i + 1, values[which])


def _stdout(lines, i):
    opening = i + 1
    if opening < len(lines) and not lines[opening].strip():
        opening += 1
    if opening >= len(lines):
        return
    mark = clauses._FENCE.fullmatch(lines[opening])
    if not mark or mark[2].lower() not in ("", "text", "plaintext"):
        return
    for end in range(opening + 1, min(len(lines), opening + 20)):
        if lines[end].strip() != mark[1]:
            continue
        content = lines[opening + 1 : end]
        if not content or not content[0].strip() or not content[-1].strip():
            return
        if any(
            s.lstrip().startswith((">>>", "...", "import ", "from ", "print(", "Traceback ", "$ "))
            for s in content
        ):
            return
        return clauses.Quote(opening + 2, end, i + 1, dict(status="ok", value=content), True)


def _variable(text, row):
    name = _VARIABLE.match(row["evidence"])
    if not name:
        return
    key = re.escape(name[1])
    starts = re.findall(r"(?m)^[ \t]*" + key + r"\s*(?:[+\-*]?=|\[|\.)", text)
    if len(starts) != 1:
        return
    return re.compile(
        r"(?i:\b(?:expect|want|need|require))\s+`"
        + key
        + r"`\s+(?i:to (?:be|equal|contain exactly)\s+(?:(?:the|an?)\s+)?"
        r"(?:(string|bytes|integer|float|list|tuple|boolean|dictionary)\s+)?)"
        r"`([^`]{1,768})`[.!]?$"
    )


def quote(text, row):
    if len(text.encode()) > 8700 or clauses._UNRELIABLE.search(text) or language.caution(text):
        return
    if re.search(r"(?m)^Linked report #\d+\s*$", text):
        return
    lines = text.split("\n")
    if len(lines) > 200 or any(len(line) > 2000 for line in lines):
        return
    printing = bool(clauses._PRINT.search(row["evidence"])) and "repr(" not in row["evidence"]
    variable = _variable(text, row)
    choices = []
    fence = None
    for i, line in enumerate(lines):
        if fence:
            if line.strip() == fence:
                fence = None
            continue
        if mark := clauses._FENCE.match(line):
            fence = mark[1]
            continue
        if not line.strip() or line.lstrip().startswith(">"):
            continue
        q = None
        if printing and _STDOUT.fullmatch(line):
            q = _stdout(lines, i)
        elif not printing:
            q = _table(lines, i)
        if q:
            choices.append(q)
        if printing:
            continue
        for sentence in re.split(r"(?<=[.!?])\s+", line.strip()):
            if _DENY.search(clauses._LITERAL.sub("", sentence)):
                continue
            if match := _RAISE.search(sentence):
                choices.append(
                    clauses.Quote(i + 1, i + 1, i + 1, dict(status="exception", exception=match[1]))
                )
                continue
            literal = _TYPED.search(sentence)
            if variable and i + 1 > row["line"] and not literal:
                literal = variable.search(sentence)
            if literal:
                choices.append(
                    clauses.Quote(i + 1, i + 1, i + 1, clauses._literal(literal[2], literal[1] or ""))
                )
        if len(choices) > 1:
            return
    if fence or len(choices) != 1 or abs(choices[0].start - row["line"]) > 40:
        return
    return choices[0]


def _candidate(text, plan, catalog):
    item = quote(text, plan)
    if not item or plan["line"] in paired._unsafe_setup(text):
        return
    answer = dict(
        line=item.start,
        end=item.end,
        label=item.label,
        expected=item.expected,
        method="display" if item.display else "statement",
        observe="lines" if item.display else "same",
        kwargs=None,
    )
    proposed = grounded._confirm(plan, answer, text, catalog)
    if item.display:
        if proposed["call"] != "str(" + plan["call"] + ").splitlines()":
            return
    elif not reader._same_operation(proposed, plan):
        return
    if paired._scope(proposed) is not proposed:
        return
    _, denied = result_review._read(text, proposed["call"])
    if any(contract.matches(item.expected, d) for d in denied):
        return
    _, symbol, test = observations.describe(proposed["spec"], catalog, item.expected)
    if not test or symbol["kind"] == "class" and item.expected["status"] == "ok":
        return
    proposed["result_source"]["method"] = "quoted_claim"
    if item.expected["status"] == "exception":
        proposed["mapping"] = (
            "The report asks for an exception. Confirm that the selected operation should raise this exact exception class."
        )
    elif item.label != item.start and not item.display:
        proposed["mapping"] = (
            "The report pairs the expected and observed results in a table. Check the column heading and the type."
        )
    return proposed


def _direct(text, plan, proposed):
    """A literal named result or an inline exception can be self-contained."""
    lines = text.split("\n")
    ref = proposed["result_source"]
    if ref["observation"] != "same" or ref["label"] != ref["line"] or ref["line"] != ref["end"]:
        return False
    line = lines[ref["line"] - 1].strip()
    evidence = plan["evidence"].strip()
    if (
        not evidence
        or evidence not in text
        or re.search(
            r"(?i)\b(?:previously|old contract|outdated|unsure|uncertain|disagree|copied|obsolete|instead|maybe|hypothetical|"
            r"someone else|another (?:example|case|call)|unrelated|not sure|ignore|retract|disregard)\b",
            text,
        )
    ):
        return False
    # Bind an exception only when the exact call immediately precedes
    # the required behavior. The exception name must match verbatim.
    expected = proposed["expected"]
    if expected["status"] == "exception":
        if plan["line"] != ref["line"]:
            return False
        exact = "`" + plan["call"] + "`"
        if text.count(exact) != 1:
            return False
        start = line.find(exact)
        if start < 0:
            return False
        prefix = line[:start].strip()
        if prefix and not re.fullmatch(r"(?i)for (?:the |my |this |our )?[a-z][a-z -]{0,42},", prefix):
            return False
        clause = re.split(r"(?<=[.!?])\s+", line[start + len(exact) :].strip(), maxsplit=1)[0]
        request = _RAISE.fullmatch(clause)
        return bool(request and request[1] == expected["exception"])
    # One assignment, one explicit sentence naming its result. Never use
    # a field, a transformed value or an answer for another expression.
    match = _variable(text, plan)
    name = _VARIABLE.match(evidence)
    if not match or not name or not 0 < ref["line"] - plan["line"] <= 12:
        return False
    remaining = "\n".join(lines[plan["line"] - 1 :])
    if len(re.findall(r"\b" + re.escape(name[1]) + r"\b", remaining)) != 2:
        return False
    if not re.fullmatch(r"[A-Za-z]\w*\s*=\s*[A-Za-z]\w*(?:\.[A-Za-z]\w*)*\([^\n;]*\)", evidence):
        return False
    first = re.split(r"(?<=[.!?])\s+", line, maxsplit=1)[0]
    return bool(match.fullmatch(re.sub(r"(?i)^(?:i|we) ", "", first)))


def refine(value, snapshot, text, *, model, deadline, cancel):
    plan = value["plan"]
    usage = value["usage"]
    if (
        not plan
        or value["alternatives"]
        or value.get("reason")
        or plan.get("expected")
        or plan.get("mapping")
        or plan.get("result_source")
        or usage["errors"]
        or usage.get("dropped_expectations")
        or time.monotonic() >= deadline
    ):
        return value
    reader._cancel(cancel)
    try:
        # Never retry the earlier reader's rejected proposal.
        if clauses.extract(text, plan):
            return value
        proposal = _candidate(text, plan, contract.Catalog(snapshot))
    except reader._INVALID:
        return value
    if not proposal:
        return value
    result = dict(value, usage=usage.copy(), events=list(value["events"]))
    if _direct(text, plan, proposal):
        proposal["result_source"]["method"] = "statement"
        paired._record(result, proposal, plan)
        return result
    if not model or usage["calls"] > tools.MAX_STEPS - 2:
        return value
    expected = contract.format_outcome(proposal["expected"])
    ref = proposal["result_source"]
    passage = "\n".join(text.split("\n")[ref["label"] - 1 : ref["end"]])
    require = dict(
        issue=text,
        operation=plan["call"],
        input_evidence=plan["evidence"],
        claim=passage,
        requirement=expected,
        observation=ref["observation"],
    )
    verify = dict(test_call=proposal["call"], check=expected, source_example=plan["evidence"], issue=text)
    for prompt, payload, label in (
        (claim_planner._SELECTOR, require, "TARGET"),
        (claim_planner._AUDITOR, verify, "MATCH"),
    ):
        reply = semantic._ask(model, prompt, payload, result, deadline, cancel)
        if not reply or reply.upper() != label or time.monotonic() > deadline:
            return result
    reader._cancel(cancel)
    result["events"].append(
        dict(stage="model", detail="Two readings of the report agree on the quoted result for this call.")
    )
    paired._record(result, proposal, plan)
    result["route"] = "model"
    return result

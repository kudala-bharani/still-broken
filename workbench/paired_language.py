"""Bound requested literals to an example or an assignment, never to a nearby API name.

Only caution() and reports_current() work on the host. Parse all untrusted Python
in the limited worker. A prose result needs both model selection and confirmation.
"""

from __future__ import annotations

import ast
import re

from . import contract, paired_evidence as pairs, report_inputs
from .report_blocks import Span, requested, uncertain

# Even a clean-looking "expected" field can belong to the wrong example.
_LOST = re.compile(
    r"(?i)\b(?:(?:not|never|haven['’]t|hasn['’]t|can['’]t|cannot|didn['’]t|unsure|unclear|forgot|lost)"
    r" (?:been )?(?:remember|tell|know|decide|clarif(?:y|ied)|sure|track of) (?:if|who|which|whether|whose|what)"
    r"|(?:reversed|swapped|mixed up) (?:the )?(?:expected|actual|fields|labels|columns)"
    r"|(?:labels|fields|columns|actual and expected|expected and actual) (?:were |got |are )?(?:swapped|reversed)"
    r"|(?:our|my) own (?:wrapper|code|helper).{0,36}(?:same name|instead)"
    r"|(?:lost|missing|dropped) (?:the |its )?(?:parent (?:message|post)|input type|original context)"
    r"|(?:retract|withdraw|disregard|crossed out|ignore) (?:my |the |that )?(?:earlier |old |first |original )?"
    r"(?:assertion|expectation|expected result|proposed test|expected output)"
    r"|(?:assertion|expectation|test) (?:is |was |has been )?(?:withdrawn|retracted|crossed out))\b"
)
_OBSERVED = re.compile(
    r"(?i)\b(?:actual(?: (?:value|output|result))?|instead (?:i|we) (?:get|got)|(?:i|we) (?:get|got|received)|"
    r"(?:it|this) (?:currently |actually |now )?(?:returns|gives|produces))\s*(?::|is|=)?\s*$"
)
_MARKED = re.compile(r"(?<!`)`([^`\n]{1,1500})`(?!`)")


def caution(text):
    prose = _MARKED.sub(" ", text)
    if _LOST.search(prose):
        return "The report questions which example or result the labels describe. Confirm the input and answer together."


def reports_current(row):
    """Strip a previous wording match if its literal follows an observation cue."""
    if (row.get("result_source") or {}).get("method") != "wording":
        return False
    excerpt = row.get("basis", "")
    value = contract.format_outcome(row["expected"])
    return any(
        token[1] == value and _OBSERVED.search(excerpt[max(token.start() - 80, 0) : token.start()])
        for token in _MARKED.finditer(excerpt)
    )


_REQUEST = re.compile(
    r"(?i)\b(?:"
    r"(?:(?:must|should|needs? to|(?:is|are) (?:meant|supposed|required) to)"
    r" (?:instead )?(?:return|give(?: me)?|produce|be|yield|come back as|equal))"
    r"|(?:(?:expected|desired|required|correct|intended) (?:return(?: value)?|output|answer|value|result)(?: is)?)"
    r"|(?:(?:i|we) (?:would |had )?(?:expect(?:ed)?|need|(?:was|were) looking for)"
    r"|expected)(?: (?:`[a-z_]\w{0,50}`|it|the (?:result|return value)))?(?: to (?:be|return|get|equal|give))?"
    r")(?:[:=]|\s)+(?:(?:exactly|just|precisely|python['’]s) )?"
    r"(?P<kind>(?:(?:(?:the|an?) )?(?:empty )?(?:float|bool(?:ean)?|int(?:eger)?|number|bytes|value|string|list|tuple|dict) )?)$"
)
_UNSAFE = re.compile(
    r"(?i)\b(?:not |never |neither |if |unless |instead of |unrelated |hypothetical |example only|"
    r"another |old |previous |historical |used to |other (?:input|case|mode)|by mistake|"
    r"at (?:least|most) |approximately |almost |about |allow(?:ed)? |leading |trailing |"
    r"file |message |log |append |prefix|suffix|header|field|fragment|column|snippet|contains?|part of|"
    r"placeholder|partial|truncated|ignore|alternativ[e]|tolerance|threshold|limit of|might|might not)\b"
)
_QUALIFIED = re.compile(r"(?i)^\s*(?:or\b|and\b|if\b|unless\b|for (?!this\b)|[+*/=<>]|[-–]\s*\d)")


def _claim(line, match):
    """An affirmative request must end at one whole typed value."""
    left = line[: match.start()]
    start = max((left.rfind(p) for p in (". ", "? ", "! ")), default=-1)
    before = left[start + 1 :].strip() if start >= 0 else left.strip()
    after = line[match.end() :].lstrip()
    cue = _REQUEST.search(before + " ")
    if not cue or _UNSAFE.search(_MARKED.sub("", before)) or _QUALIFIED.match(after.lstrip(", ")):
        return None
    if after and not re.match(
        r"(?i)^(?:[.,!;:(]|as (?:the |a )?(?:result|return|output)|back\b|object\b|for this\b)", after
    ):
        return None
    if pairs._INCOMPLETE.search(match[1]) or after.startswith(("...", "…")):
        return None
    kind = (cue["kind"] or "").lower()
    try:
        answer = requested(kind.replace("empty ", "") + match[0])
    except ValueError:
        return None
    if answer["status"] != "ok" or ("empty " in kind and contract.decode(answer["value"])):
        return None
    return answer


def sentences(doc, inputs, examples, seen):
    # Remember a second call even if one of its arguments cannot be
    # resolved. Lack of a compilable example does not establish ownership.
    inputs_seen = {id(x.item) for x in inputs}
    if any(isinstance(x.expr, (ast.Call, ast.Subscript)) and id(x) not in inputs_seen for x in seen):
        return
    entries = []
    for hit in inputs:
        item = hit.item
        if item.position is not None or item.line != item.end or hit.presentation != "return":
            continue
        if call := examples._qualify(hit.value):
            entries.append((pairs.Example(item.line, item.end, call, "return"), item.assigned))
    if not entries or len(entries) > 12:
        return
    calls = {item.call for item, _ in entries}
    for n, line in enumerate(doc.lines, 1):
        if (
            n in doc.fenced
            or len(line) > 2400
            or line.lstrip().startswith((">", "#", "|", "~~"))
            or uncertain(line)
            or line.count("`") % 2
            or "~~" in line
        ):
            continue
        for m in _MARKED.finditer(line):
            if not (data := _claim(line, m)):
                continue
            # One operation, or a unique explicit result name. Two
            # assignments from a single API can describe different modes.
            refs = {k for _, k in entries if k and f"`{k}`" in line[: m.start()]}
            eligible = [
                ex for ex, k in entries if ex.line <= n <= ex.end + 24 and (not refs or k in refs)
            ]
            if (
                not eligible
                or len({ex.call for ex in eligible}) != 1
                or (len(calls) > 1 and len(refs) != 1)
            ):
                continue
            if refs and any(
                re.search(r"(?m)^\s*" + re.escape(key) + r"\s*=(?!=)", s)
                for key in refs
                for s in doc.lines[eligible[-1].end : n - 1]
            ):
                continue
            yield pairs._packet(eligible[-1], Span(n, n, m[0], n, "prose"), "sentence", data)


_COLUMN = {
    "call": {"call", "input expression", "expression", "invocation", "python call"},
    "want": {
        "expected",
        "desired",
        "expected result",
        "expected return",
        "expected return value",
        "required result",
        "desired result",
        "correct result",
    },
    "got": {
        "actual",
        "received",
        "observed",
        "what i see",
        "actual result",
        "actual return",
        "actual return value",
        "current result",
        "current",
    },
}


def _cells(text):
    fields = text.strip().strip("|").split("|")
    if len(fields) == 3 and all(x.strip() for x in fields):
        return [field.strip() for field in fields]
    return []


def tables(doc, examples):
    """Align all three columns before pairing cell values, regardless of order."""
    for label, line in enumerate(doc.lines[:-2], 1):
        if label in doc.fenced or "|" not in line:
            continue
        fields = _cells(line)
        indexes = {
            role: i
            for i, x in enumerate(fields)
            for role, names in _COLUMN.items()
            if x.strip("*").casefold() in names
        }
        if len(indexes) != 3:
            continue
        sep = _cells(doc.lines[label])
        if not sep or not all(re.fullmatch(":?-{3,}:?", x) for x in sep):
            continue
        for n in range(label + 2, len(doc.lines) + 1):
            cells = _cells(doc.lines[n - 1])
            if n in doc.fenced or not cells:
                break
            selected = _MARKED.fullmatch(cells[indexes["call"]])
            if not selected or any(pairs._INCOMPLETE.search(x) for x in cells):
                continue
            try:
                node = ast.parse(selected[1], mode="eval").body
            except SyntaxError:
                continue
            if (
                not isinstance(node, ast.Call)
                or not report_inputs._pure(node)
                or not (call := examples._qualify(node))
            ):
                continue
            want = pairs._data(cells[indexes["want"]])
            got = pairs._data(cells[indexes["got"]])
            if not want or not got or contract.matches(want, got):
                continue
            yield pairs._packet(
                pairs.Example(n, n, call, "return"),
                Span(n, n, cells[indexes["want"]], label, "row"),
                "columns",
                want,
                strong=True,
            )


def comparisons(doc, examples):
    """Only an explicitly requested equality can provide its own assertion."""
    for n, line in enumerate(doc.lines, 1):
        if n in doc.fenced or not (m := _MARKED.fullmatch(line.strip())) or "==" not in m[1]:
            continue
        intro = " ".join(doc.lines[max(0, n - 5) : n - 1])
        if (
            not re.search(r"(?i)\b(?:comparison|assertion|equality|invariant)\b", intro)
            or not re.search(
                r"(?i)\b(?:make (?:this|it) pass|(?:need|needs) to hold|should (?:hold|pass)|must (?:hold|pass))\b",
                intro,
            )
            or uncertain(intro)
            or _UNSAFE.search(intro)
        ):
            continue
        try:
            node = ast.parse(m[1], mode="eval").body
        except SyntaxError:
            continue
        if not isinstance(node, ast.Compare) or len(node.ops) != 1 or not isinstance(node.ops[0], ast.Eq):
            continue
        a, b = node.left, node.comparators[0]
        if isinstance(b, ast.Call):
            a, b = b, a
        if (
            not isinstance(a, ast.Call)
            or not report_inputs._pure(a)
            or not (call := examples._qualify(a))
        ):
            continue
        # Parse the source segment, never an unparsed value with lost string boundaries.
        token = ast.get_source_segment(m[1], b)
        if token and (expected := pairs._data(token)):
            yield pairs._packet(
                pairs.Example(n, n, call, "return"),
                Span(n, n, token, n, "comparison"),
                "invariant",
                expected,
            )

"""Report-only expectation evidence which needs the selected operation as context.

These rules never inspect an execution, issue history, diff, or model output.
They may produce a comparison rather than choosing one of two acceptable values.
"""

from __future__ import annotations

import re
from . import bindings, contract, evidence, predicates

_LABEL = re.compile(
    r"^\s*#\s*(?:expected|desired)(?:\s+(?:result|output|value))?"
    r"(?:\s+(?:should|would)\s+be|\s+is|\s*[:=])\s*(.+?)\s*$",
    re.I,
)
_EXC = re.compile(r"(?:raises?\s+)?`?([A-Za-z]\w{0,60}(?:Error|Exception))`?\.?", re.I)
_TOKEN = re.compile(r":[\w+-]{1,95}:", re.UNICODE)
_OUTPUT = re.compile(r"^\s*(.{1,260}?)\s+#\s*(.{1,120}?)\s*$")
_VERSION = re.compile(r"(?i)(?:released\s+)?v?\d+(?:\.\d+){1,3}\s*\(released\)")
_EITHER = re.compile(
    r"\b(?:[Tt]he )?(?:[Ee]xpected|[Dd]esired) (?:output|result|string) (?:is|would be|should be) either "
    r"(?P<one>['\"][^'\"\\\n]{1,128}['\"]) or (?P<two>['\"][^'\"\\\n]{1,128}['\"])(?:[.]|$)"
)


def _annotation(raw):
    # Unquoted machine tokens must be self-delimited. Natural language and
    # alternative spellings of booleans are not exact Python strings.
    if _TOKEN.fullmatch(raw):
        return {"status": "ok", "value": raw}
    if (exc := _EXC.fullmatch(raw)) and exc[1][0].isupper():
        return {"status": "exception", "exception": exc[1]}
    return None


def _local(text, lines, row):
    start = row["line"]
    first = lines[start - 1]
    if len(first) > 1500 or ";" in first or first.strip().startswith("#"):
        return None
    # A simple comment must immediately follow the chosen input or printed
    # observation, with at most two other output comments in between.
    match = None
    for line in lines[start : start + 4]:
        if not line.strip().startswith("#"):
            break
        if label := _LABEL.fullmatch(line):
            if match:
                return None
            value = _annotation(label[1])
            if not value:
                return None
            match = (value, line.strip(), "The next comment names the desired result for this example.")
        elif not re.fullmatch(r"\s*#\s*>\s*.{1,200}", line):
            break
    if match:
        if sum(other.strip() == first.strip() for other in lines) > 1:
            return None
        return match
    # Older output alone is never enough. Require a stated regression, the
    # same call, a single current and a single explicitly released result.
    if not first.strip().startswith(">>> ") or not re.search(r"(?i)\b(?:is|as) a regression\b", text):
        return None
    if len(lines) <= start + 1 or re.search(
        r"(?i)\b(?:not a regression|intentional(?:ly)?|by design)\b", text
    ):
        return None
    left, right = (_OUTPUT.fullmatch(line) for line in lines[start : start + 2])
    if not left or not right or not re.fullmatch(r"current(?: main| master)?", left[2], re.I):
        return None
    if not _VERSION.fullmatch(right[2]) or left[1] == right[1]:
        return None
    # Require the earlier string to match the exact original input. This
    # supports identity regressions without guessing a general transformation.
    try:
        before = evidence.parse_literal(left[1])
        released = evidence.parse_literal(right[1])
    except ValueError:
        return None
    spec = row["spec"]
    if (
        type(before) is str
        and type(released) is str
        and before != released
        and spec.get("args") == [released]
        and not spec.get("kwargs")
        and set(spec) == {"module", "function", "args", "kwargs"}
    ):
        return (
            {"status": "ok", "value": released},
            lines[start + 1].strip(),
            "The report calls this a regression. Confirm that the released output is the intended behavior.",
        )
    return None


def _alternatives(text, row, catalog):
    matches = list(_EITHER.finditer(text))
    if len(matches) != 1:
        return None
    match = matches[0]
    # Explicit alternatives must belong to this input. Accept a direct statement,
    # or an expected-behavior section immediately following the same example.
    before = text[: match.start()]
    typed = bindings.blank(before, bindings.outputs(text)).split("\n")
    if len(typed) <= row["line"]:
        return None
    call = typed[row["line"] - 1].strip()
    if not call:
        return None
    last = max(i for i, line in enumerate(typed[:-1]) if line.strip() == call)
    gap = [
        s.strip()
        for s in typed[last + 1 : -1]
        if s.strip() and not re.fullmatch(r"\s*(?:`{3,}|~{3,})\s*", s)
    ]
    heading = len(gap) == 1 and re.fullmatch(
        r"(?i)#{1,6}\s+expected(?: (?:behavior|result|output))?\s*:?", gap[0]
    )
    if gap and not heading:
        return None
    if typed[-1].strip() and not (heading and re.fullmatch(r"[^()`\n]{1,256}[.?!]\s+", typed[-1])):
        return None
    if re.search(
        r"(?i)\b(?:not|wrong|actual|unlikely|incorrect|if|unless)\b",
        re.split(r"[.?!]\s+|\n", text[: match.start()])[-1],
    ):
        return None
    if not re.search(r"(?i)\b(?:string|as text|string representation)\b", text):
        return None
    # No second desired outcome, loose punctuation or qualifier after the choice.
    if match[0][-1] == "." and text[match.end() :].partition("\n")[0].strip():
        return None
    if any(_LABEL.fullmatch(line) for line in text.split("\n")):
        return None
    one, two = match["one"], match["two"]
    if one[0] != one[-1] or two[0] != two[-1] or one[1:-1] == two[1:-1]:
        return None
    accepted = (one[1:-1], two[1:-1])
    try:
        name, _, _ = predicates.describe(row["spec"], catalog)
        spec = predicates.parse_call(f"str({name}) in {accepted!r}", catalog)
        if spec.get("grammar") != predicates.GRAMMAR:
            return None
    except ValueError:
        return None
    return dict(
        row,
        spec=spec,
        expected={"status": "ok", "value": True},
        basis=match[0],
        mapping="The report permits either string. This comparison checks the displayed value against both.",
    )


def enrich(text, options, catalog):
    """Retain the original quotation. Never override a bound assertion."""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    result = []
    for row in options:
        if row["expected"] is None and 1 <= row["line"] <= len(lines):
            match = _local(text, lines, row)
            if match is not None:
                item, basis, why = match
                contract.validate_expected(item, optional=False)
                row = dict(row, expected=item, basis=basis, mapping=why)
            elif len(options) == 1:
                row = _alternatives(text, row, catalog) or row
        result.append(row)
    return result

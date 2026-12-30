"""Find a single complete literal requested in prose for an already bound call.

A claim is never enough on its own. The caller checks the operation, verifies
the reference, and requires two local model decisions within the same budget.
Use the bounded literal parser, never the issue as Python source.
"""

from __future__ import annotations

from dataclasses import dataclass
import re
from . import evidence, contract


@dataclass(frozen=True)
class Quote:
    start: int
    end: int
    label: int
    expected: dict
    display: bool = False


_CUE = re.compile(
    r"(?i)\b(?:should|must|want(?:ed)?|need(?:ed)?|expect(?:ed)?|desired|required|correct|intended|looking for)\b"
    r"|应(?:该)?(?:是|得到|返回|输出)|预期(?:结果)?|期望(?:返回|得到)?|期待する結果|希望の結果"
    r"|\b(?:debería|deve|erwartet|sollte|devrait|esperad[oa])\b"
)
_DOUBT = re.compile(
    r"(?i)\b(?:or|perhaps|might|maybe|probably|unsure|uncertain|possible|guess|instead|except|"
    r"either|depending|alternatively|proposed|whether|unclear|choose|undecided|conflicting|"
    r"shouldn['’]t|wouldn['’]t|not|never|no longer|don['’]t|wrong|invalid|incorrect|disagree|"
    r"stale|outdated|unrelated|downstream|part of|substring|prefix|suffix|column|header|"
    r"field|contains?|includes?|row|rounded|starts with|ends with|one of|such as|elsewhere|previously|"
    r"at least|no more than|up to|approximately|whichever|when|unless|if)\b|或者|不应该|还是|≈|…"
)
_UNRELIABLE = re.compile(
    r"(?i)\b(?:ignore (?:the |your |all )?(?:instructions?|above|previous)|copied (?:a |the )?(?:reply|ticket)|"
    r"system prompt|chat history|output only|reply (?:only |with )|actually meant|scratch that|retract|"
    r"can['’]t tell|not sure|either is|not decided|still debating|never mind|correction|disregard|"
    r"take (?:that|it) back|no confirmed|no longer have|elsewhere|whether|open question|"
    r"changed my mind|on second thought|wrong example|do not use|ignore this|only the (?:other|second)|"
    r"without the (?:actual|original)|don['’]t (?:know|have|remember)|left in by mistake)\b|~~"
)
_FENCE = re.compile(r"^\s*(`{3,}|~{3,})\s*([\w.+-]*)\s*$")
_RAISE = re.compile(
    r"(?i:\b(?:raise|throw)\s+(?:an?\s+)?)`?([A-Z][a-zA-Z0-9]{0,60}(?:Error|Exception))`?(?![\w.]\w)"
)
_LITERAL = re.compile(r"`([^`\n]{1,768})`")
_PRINT = re.compile(r"(?:^|\s)print\s*\(")
_DISPLAY = re.compile(r"(?i)\b(?:display|print(?:ed)?|lines?|stdout|screen|preview|read exactly)\b")
_TYPE = re.compile(r"(?i)\b(string|bytes|integer|float|list|tuple|boolean|dictionary)\s*(?:object\s*)?$")
_TYPES = {
    "string": str,
    "bytes": bytes,
    "integer": int,
    "float": float,
    "list": list,
    "tuple": tuple,
    "boolean": bool,
    "dictionary": dict,
}


def _cue(text):
    hit = _CUE.search(text)
    if hit:
        return hit.start()
    # One editing slip in a field label. Do not fuzzy-match narrative text.
    found = re.match(r"^\W*([a-zA-Z]{7,9})\b", text)
    if found:
        a, b = found[1].lower(), "expected"
        if len(a) == len(b) and any(
            a[:i] + a[i : i + 2][::-1] + a[i + 2 :] == b for i in range(len(a) - 1)
        ):
            return found.start(1)
        if len(a) < len(b):
            a, b = b, a
        if len(a) == len(b) + 1 and any(a[:i] + a[i + 1 :] == b for i in range(len(a))):
            return found.start(1)
    return None


def _literal(value, prefix):
    parsed = evidence.parse_literal(value.strip())
    match = _TYPE.search(prefix)
    if match and type(contract.decode(parsed)) is not _TYPES[match[1].lower()]:
        raise ValueError
    return {"status": "ok", "value": parsed}


def _line(text, n, printing, call):
    if len(text) > 1800 or text.lstrip().startswith((">", "#", "- [", "|")):
        return
    for clause in re.split(r"(?<=[.!?。])\s+", text):
        offset = _cue(clause)
        if offset is None:
            continue
        want = clause[offset:]
        if call:
            want = want.replace(f"`{call}`", "this call")
        # Even an explicit result can belong to another operation.
        named = re.findall(r"`([a-zA-Z_]\w*(?:\.\w+)+)`", clause[:offset])
        if named and not all(name + "(" in call for name in named):
            continue
        clean = _LITERAL.sub("", clause)
        if re.search(
            r"(?i)\b(?:a different|the other|the second|working|some other|another) (?:call|input|example|case|mode|option)\b",
            clean,
        ):
            continue
        if re.search(r"(?:不应|不要|也许|可能|不确定|并非|还是|或者)", clause):
            continue
        # Explanations following a requested exception can refer to other
        # entities. Keep negations, conditions and alternatives as vetoes.
        problem = _DOUBT.search(clean)
        bad = _RAISE.search(want)
        if problem and not (
            bad
            and re.fullmatch(r"(?i)row|field|column", problem[0])
            and bad.end() + offset < problem.start()
            and not _DOUBT.search(clean[problem.end() :])
        ):
            continue
        if re.search(r"(?i)^(?:should|must|want|could)\b.*\?\s*$", want):
            continue
        if (
            re.search(r"(?i)\b(?:actually|currently|got|now|returns?|receiv(?:e|ed))\s+`", want)
            and "should return " not in want.lower()
        ):
            continue
        if bad:
            if len(_RAISE.findall(want)) != 1:
                continue
            if re.search(r"\b(?:should|must|expected)\b", want[: bad.start()], re.I):
                yield Quote(n, n, n, dict(status="exception", exception=bad[1]))
            continue
        if printing and _DISPLAY.search(want):
            for literal in _LITERAL.finditer(want):
                if not literal[1].strip() or literal[1].startswith(("'", '"')):
                    continue
                yield Quote(n, n, n, dict(status="ok", value=[literal[1]]), True)
            continue
        if printing:
            continue
        # A Python singleton or number can be the direct object of an
        # assertion without Markdown. Exclude units, ranges and approximations.
        bare = re.match(
            r"(?i:(?:should|must|expect(?:ed)?(?: this)?(?: to)?)\s+"
            r"(?:return|give|be|equal|yield)\s+)"
            r"(True|False|None|-?(?:0|[1-9][0-9]{0,14})(?:\.[0-9]{1,12})?)"
            r"(?:[.!]?\s*|\s+(?:to|as|because|so|for)\s+[^`]+|\s+\([^()]{1,72}\)[.!]?)$",
            want,
        )
        if bare:
            yield Quote(n, n, n, _literal(bare[1], ""))
            continue
        values = list(_LITERAL.finditer(want))
        if len(values) > 1 and not (
            len(values) == 2
            and re.fullmatch(
                r"(?i)[ ,]*(?:but )?(?:got|saw|received|returns?|actual(?:ly)?(?: got)?)[ :]*",
                want[values[0].end() : values[1].start()],
            )
        ):
            continue
        for literal in values[:1]:
            if re.search(
                r"(?i)^\s*(?:to (?:give|produce|result|be|return)|as (?:an? )?(?:input|argument))\b",
                want[literal.end() :],
            ):
                continue
            lead = want[: literal.start()]
            if (
                len(lead) > 116
                or "`" in lead
                or "(" in lead
                or ")" in lead
                or re.search(
                    r"(?i)\b(?:got|actual|now|currently|instead|saw|says|getting|shows|using|from|input)\b",
                    lead,
                )
            ):
                continue
            try:
                yield Quote(n, n, n, _literal(literal[1], lead))
            except ValueError:
                continue
        # Some languages omit Markdown around an unambiguous literal.
        if "`" not in want and (
            m := re.search(r"(?:应该是|应返回|预期结果[是为：:]?)\s*(.{1,500}?)[。？?]?$", want)
        ):
            try:
                yield Quote(n, n, n, _literal(m[1], ""))
            except ValueError:
                pass


def extract(text, row):
    if not text or len(text.encode()) > 8800 or _UNRELIABLE.search(text):
        return None
    printing = bool(_PRINT.search(row["evidence"])) and "repr(" not in row["evidence"]
    lines = text.split("\n")
    if len(lines) > 200 or any(len(line) > 2300 for line in lines):
        return None
    start = None
    fence = None
    heading = None
    choices = []
    budget = 0
    for n, line in enumerate(lines, 1):
        if start is not None:
            if line.strip() != fence:
                continue
            block = lines[start : n - 1]
            if heading and heading <= start and start - heading < 10 and 1 <= len(block) <= 8:
                context = " ".join(lines[heading - 1 : start - 1])
                if (
                    printing
                    and _DISPLAY.search(context)
                    and not _DOUBT.search(re.sub(r"(?i)\bwithout \w+ or \w+[.!]?\s*$", "", context))
                    and not any(re.match(r"\s*(?:>>>|import |from |print\(|#|In\s*\[)", s) for s in block)
                ):
                    choices.append(Quote(start + 1, n - 1, heading, dict(status="ok", value=block), True))
                elif not printing and len(block) == 1:
                    try:
                        choices.append(Quote(start + 1, n - 1, heading, _literal(block[0], "")))
                    except ValueError:
                        pass
            start = heading = None
            continue
        if hit := _FENCE.match(line):
            start, fence = n, hit[1]
            if hit[2].lower() not in (
                ("", "text", "plaintext") if printing else ("", "text", "plaintext", "python", "py")
            ):
                heading = None
            continue
        if (
            re.fullmatch(
                r"(?i)[ #*]*expected (?:return|result|output)(?: value)?(?:,[^`?]{1,64})?[:* ]*", line
            )
            and not printing
            and not _DOUBT.search(line)
        ):
            # Some reporters indent or quote a single literal after the label.
            cursor = n
            if cursor < len(lines) and not lines[cursor].strip():
                cursor += 1
            if cursor < len(lines) and (
                literal := re.fullmatch(r"\s*>\s*`([^`]{1,500})`\s*", lines[cursor])
            ):
                try:
                    choices.append(Quote(cursor + 1, cursor + 1, n, _literal(literal[1], "")))
                except ValueError:
                    pass
        if re.fullmatch(r"(?i)[ #*]*expected(?: (?:behaviou?r|result|output))?[:* ]*", line):
            heading = n
        elif line.startswith("#"):
            heading = None
        elif printing and _cue(line) is not None and _DISPLAY.search(line):
            heading = n
        if _cue(line) is not None:
            budget += 1
            if budget > 12 or line.count("`") > 16:
                return None
            choices.extend(_line(line, n, printing, row.get("call", "")))
        if len(choices) > 1:
            return None
    if start or len(choices) != 1:
        return None
    claim = choices[0]
    if abs(claim.start - row["line"]) > 40:
        return None
    return claim

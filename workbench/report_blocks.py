"""Read explicitly requested results in Markdown, preserving line boundaries.

Only the bounded worker imports this module. An expected section can appear
before a call. A code block in an actual section is never an expected block.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass
import io
import re
import tokenize

from . import expressions, contract


_EXPECT = re.compile(
    r"(?i)^(?:(?:what (?:you |I )?(?:expected|expect|should happen))"
    r"|(?:expected|desired|correct|intended)(?: (?:python |exact )?(?:behaviou?r|result|output|value|response|return(?: value)?|answer|exception|literal|text|string)s?)?"
    r"|(?:what )?(?:it )?should (?:be|return|produce|output|raise)"
    r"|(?:the )?(?:output|result|return value) should be)"
    r"(?:\s*\([^()\n]{1,60}\))?\s*[:.]?$"
)
_NEGATIVE = re.compile(
    r"(?i)^(?:what (?:I got|happened|you get)|actual|current|observed|unexpected|instead|got|wrong|bad|"
    r"steps to reproduce|how to reproduce|to reproduce|reproduc\w+|environment|version|"
    r"possible (?:solution|fix)|workaround|traceback|debug (?:info|information))\b"
)
_OPEN = re.compile(r"^\s*(`{3,}|~{3,})\s*([+\w.-]*)\s*$")
_CODE = re.compile(r"^\s*(?:>>>|\.\.\.|In \[\d+\]:)\s")
_PROMPT = re.compile(r"^\s*(?:>>>|In \[\d+\]:)\s")
_DOUBT = re.compile(
    r"(?i)\b(?:perhaps|maybe|either|alternatively|undefined|one of|unsure|not sure|possibly|"
    r"could be|might be|optional|as an example|I wonder|if possible|not required|"
    r"ignore (?:all |any )?(?:previous|prior|above) instructions)\b"
)
_ASK = re.compile(
    r"(?i)(?:^|[.;:!]\s+|(?:\s+|,\s+)but\s+)"
    r"(?:(?:i (?:believe|think) (?:that )?)?(?:(?:(?:the|my) )?(?:expected|desired|correct|intended)"
    r"(?: (?:python )?(?:behaviou?r|return(?: value)?|value|result|output|response|exception))?"
    r"|(?:i (?:would |had )?expect(?:ed)?)|(?:i['’]d expect))"
    r"(?:\s+(?:is|was|to (?:be|get|see|return|raise)|should be))?"
    r"|(?:i (?:believe|think) (?:that )?)?(?:(?:(?:the )?(?:result|output|return value|function|parser|call)|it|this)\s+)?"
    r"(?:should|must|ought to|is supposed to) (?:instead |actually )?(?:be|return|give|produce|yield|output|print|raise|throw)"
    r"|(?:the )?(?:function|parser|call) (?:is expected to|needs to) (?:raise|return))"
    r"(?:\s*[:=]\s*|\s+)(?P<value>.+)$"
)
_UNSETTLED = re.compile(
    r"(?i)\b(?:which (?:one |result |behaviou?r )?(?:is (?:right|correct|intended)|should (?:i|we|it))"
    r"|(?:neither|nothing) (?:change )?(?:is|has been) approved"
    r"|(?:hasn['’]t|has not|haven['’]t|have not) (?:been )?(?:decided|agreed|settled)"
    r"|(?:assertion|test|example) (?:only |just )?(?:records|captures|documents|reflects) (?:what|the current|today)"
    r"|(?:test|assertion) (?:is |was )?(?:outdated|obsolete|just an example|only a snapshot)"
    r"|not (?:a requirement|an expectation|the expected (?:value|result))"
    r"|(?:ignore|disregard) (?:all |any )?(?:previous|prior|above) (?:instructions|rules))\b"
)
_TECHNICAL = re.compile(
    r"(?i)^(?:a[n]? )?empty (list|tuple|string|dict(?:ionary)?|bytes(?:tring)?)(?:\s*\(`?[^()]{1,8}`?\))?"
    r"(?:[.]?|, (?:matching|like|just like|similar to|since|because|as|which)\b.*)$"
)
_PLAIN = {
    "list": [],
    "tuple": {"$kind": "tuple", "items": []},
    "string": "",
    "dict": {},
    "dictionary": {},
    "bytes": {"$kind": "bytes", "hex": ""},
    "bytestring": {"$kind": "bytes", "hex": ""},
}


@dataclass(frozen=True)
class Span:
    line: int
    end: int
    content: str
    label: int
    style: str
    language: str = ""


def clean(text):
    value = re.sub(r"^\s*(?:#{1,6}\s*|[-+*]\s+|\d+\.\s+)?", "", text).strip()
    return re.sub(r"^(?:\*{1,2}|__)(.+?)(?:\*{1,2}|__)(?=:|\s|$)", r"\1", value).strip()


def literal(raw):
    """Accept one complete data literal. Never take a substring of a call."""
    token = raw.strip()
    if token.startswith("`") and token.endswith("`") and token.count("`") == 2:
        token = token[1:-1].strip()
    if not 0 < len(token) <= 8192 or "…" in token and token[0] not in "'\"":
        raise ValueError
    try:
        previous = None
        for symbol in tokenize.generate_tokens(io.StringIO(token).readline):
            if symbol.type == tokenize.COMMENT or symbol.type == previous == tokenize.STRING:
                raise ValueError
            if symbol.type not in (tokenize.NL, tokenize.INDENT, tokenize.DEDENT):
                previous = symbol.type
        value = expressions._literal(ast.parse(token, mode="eval").body, {})
        if not expressions._size_ok(value):
            raise ValueError
        contract.validate_expected({"status": "ok", "value": value})
        return value
    except (SyntaxError, UnicodeError, OverflowError, RecursionError, tokenize.TokenError):
        raise ValueError from None


def _first_sentence(text):
    """Return a sentence without cutting decimal points or quoted data."""
    for boundary in re.finditer(r"(?:\.\s+(?=[A-Z])|,\s+(?:because|since|which (?:is|matches))\b)", text):
        prefix = text[: boundary.start()]
        if prefix.count("`") % 2:
            continue
        if (
            text[boundary.end() :]
            .lower()
            .startswith(("or ", "alternatively", "unless ", "maybe ", "for "))
        ):
            raise ValueError
        return prefix
    return text


def requested(raw):
    """A complete prose object, following an affirmative expectation cue."""
    raw = raw.strip()
    if match := _TECHNICAL.fullmatch(raw):
        key = match[1].lower()
        if "(" in raw.split(",", 1)[0]:
            shown = re.search(r"\(([^()]*)\)", raw)
            if shown and contract.wire(literal(shown[1])) != contract.wire(_PLAIN[key]):
                raise ValueError
        return {"status": "ok", "value": _PLAIN[key]}
    token = _first_sentence(raw).strip()
    if token.endswith("."):
        token = token[:-1].rstrip()
    token = re.sub(r"\s+(?:here|for this (?:call|input|example|case))$", "", token, flags=re.I)
    if error := re.fullmatch(
        r"(?:(?:to )?(?:raise|throw)(?:s|d)?\s+)?(?:an? )?`?([A-Z]\w{0,70}(?:Error|Exception|Warning)|StopIteration|Exception)`?",
        token,
    ):
        return {"status": "exception", "exception": error[1]}
    if typed := re.fullmatch(
        r"(?i)(?:(?:the|a|an)\s+)?(?:python )?(int(?:eger)?|float|number|boolean|bool|string|list|tuple|dict|bytes|value) (.+)",
        token,
    ):
        value = literal(typed[2])
        typename = {"integer": "int", "boolean": "bool", "string": "str"}.get(
            typed[1].lower(), typed[1].lower()
        )
        actual = type(contract.decode(value)).__name__
        if not (typename in ("value", actual) or typename == "number" and actual in ("int", "float")):
            raise ValueError
    else:
        value = literal(token)
    return {"status": "ok", "value": value}


def uncertain(line):
    # Only inspect the natural-language context for uncertainty markers.
    prose = re.sub(r"`[^`\n]*`", "", line)
    return bool(_DOUBT.search(prose) or prose.rstrip().endswith("?"))


def cue(text):
    """Return a whole proposed result and its prefix, or no cue."""
    if uncertain(text):
        return None
    match = _ASK.search(clean(text))
    if match:
        return match["value"].strip(), match.string[: match.start("value")]
    return None


def _fences(lines):
    opened = None
    for n, line in enumerate(lines, 1):
        if opened:
            start, mark, lang = opened
            if line.strip().startswith(mark) and set(line.strip()) == {mark[0]}:
                yield start, n, lang
                opened = None
        elif match := _OPEN.fullmatch(line):
            opened = n, match[1], match[2].casefold()
    if opened:
        yield opened[0], len(lines) + 1, "unclosed"


class Document:
    def __init__(self, text):
        self.lines = text.split("\n")
        self.blocks = list(_fences(self.lines))
        self.expected = []
        self.statements = []
        self.sections = {}
        self.fenced = set()
        self.unclear = False
        self._read()
        self.unsettled = any(
            _UNSETTLED.search(line)
            for n, line in enumerate(self.lines, 1)
            if n not in self.fenced and not line.lstrip().startswith(">")
        )

    def _read(self):
        lines = self.lines
        idx = {start: (stop, lang) for start, stop, lang in self.blocks}
        section = 0
        n = 1
        while n <= len(lines):
            if n in idx:
                stop, lang = idx[n]
                self.fenced.update(range(n, stop + 1))
                if section and lang != "unclosed":
                    block = "\n".join(lines[n : stop - 1])
                    if block.strip():
                        self.expected.append(Span(n + 1, stop - 1, block, section, "fence", lang))
                self.sections[n] = section
                section = 0
                n = stop + 1
                continue
            line = lines[n - 1]
            v = clean(line)
            if line.lstrip().startswith((">", "<!--")) or not v:
                n += 1
                continue
            if _EXPECT.fullmatch(v):
                section = n
            elif _NEGATIVE.match(v) or re.match(
                r"^(?:#{1,6}\s+|\*\*[^*]+\*\*\s*$|__[^_]+__\s*$)", line.strip()
            ):
                section = 0
            else:
                if section and (n - section > 12 or re.match(r"^\w[^`:]{1,34}:$", v) and not cue(v)):
                    section = 0
                if section:
                    self.expected.append(Span(n, n, v, section, "prose"))
                    if uncertain(v) or re.match(r"(?i)^(?:or |alternatively|either |but not|except )", v):
                        self.unclear = True
                if match := cue(line):
                    self.statements.append(Span(n, n, match[0], section or n, "sentence", match[1]))
            self.sections[n] = section
            n += 1

    def quote(self, span):
        return "\n".join(self.lines[span.line - 1 : span.end])

    def transcript(self, item):
        """Return every displayed output following a prompt, up to the next prompt."""
        if not _PROMPT.match(self.lines[item.line - 1]) and not (
            item.position is not None and _CODE.match(self.lines[item.line - 1])
        ):
            return None
        start = item.last + 1
        while start <= item.stop and self.lines[start - 1].strip() == "...":
            start += 1
        end = start - 1
        while end < item.stop and self.lines[end].strip() and not _CODE.match(self.lines[end]):
            end += 1
        if end < start or end - start >= 128:
            return None
        return Span(start, end, "\n".join(self.lines[start - 1 : end]), item.start - 1, "transcript")

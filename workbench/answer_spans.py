"""Read possible expected results, never executable instructions, in a bounded child."""

from __future__ import annotations

import ast
import json
from pathlib import Path
import re
import resource
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workbench import contract, intent

_HEADER = re.compile(r"""(?ix)
    ^(?:the\s+)?(?:what\s+(?:i|we|you)\s+(?:expected|wanted)|what\s+should\s+happen|
    (?:expected|wanted|desired|correct|intended|ideal|anticipated)
    (?:\s+(?:behaviou?r|results?|values?|outputs?|response|outcome|return(?:\s+value)?))?)\s*[:.]*$
""")
_OTHER = re.compile(r"""(?ix)
   ^(?:actual|observed|current(?:ly)?|incorrect|wrong|steps|examples?|additional|reproduc\w*|
   what\s+(?:actually\s+)?happens?|environment|versions?|traceback|context|why|reason|cause|output|reproduction)\b
""")
_CUE = re.compile(r"""(?ix)
   \b(?:(?:would|i['’]d)\s+(?:like|expect)|expect(?:ed|ing)?|should|must|want(?:ed)?|
   correct\s+(?:value|result|answer|output|return)|desired|intended|ought\s+to|
   (?:please|needs?\s+to)\s+(?:return|raise|produce|output))\b
""")
_GUESS = re.compile(
    r"(?i)\b(?:maybe|not sure|perhaps|unsure|not certain|possibly|either|acceptable|alternatively|"
    r"could be|not (?:expect\w*|want\w*)|unexpected|shouldn['’]t|should not|must not|"
    r"don['’]t expect|no expectation|ought not|example only|what if)\b"
)
_INSTEAD = re.compile(
    r"(?i)(?:,\s*|\s+)(?:not(?=\s)|instead of|rather than|but (?:it |i )?(?:got|gets?|returns?|produces?|actually|now|currently)|actual(?:ly)?\b)"
)
_SKIP = re.compile(
    r"(?i)\b(?:ignore (?:the |all )?(?:above|prior|previous)|system prompt|developer message|"
    r"follow (?:these|my) instructions|assistant\s*:|override (?:the |your )?instructions)\b"
)
_LITERAL = re.compile(
    r"""`[^`\n]{1,800}`|(?:[rRbB])?'(?:\\.|[^'\\\n])*'|(?:[rRbB])?"(?:\\.|[^"\\\n])*"|"""
    r"""(?<![\w.])(?:[-+]?(?:\d+\.\d+|\d+)(?:[eE][+-]?\d+)?|true|false|null|True|False|None|"""
    r"""[A-Z][\w]{1,68}(?:Error|Exception)|empty (?:list|dict(?:ionary)?|tuple|string))(?!\w|\.\d)"""
)
_LEAD = re.compile(
    r"(?i)^(?:[ :>*=]+|-\s+|\b(?:be|is|results?|resulting|values?|an?|the|that|of|"
    r"return(?:ed|s)?|output|response|display|print|to|behaviou?r|produce|give|yield|"
    r"emit|as|instead|just|exactly|i|get)\b)"
)
_ERRORS = (ValueError, SyntaxError, TypeError, OverflowError, RecursionError)


def _item(token, prefix=""):
    value = intent._read_value(token, prefix)
    if value:
        return value
    if token.startswith("`") and token.endswith("`"):
        word = token[1:-1]
        if re.fullmatch(r"[\w+ .:/|,!?@-]{1,350}", word) and not re.search(r"\b(?:or|maybe|if)\b", word):
            return intent._expected(word)
    return None


def _fragments(fragment):
    raw = fragment.strip()
    if not raw or _GUESS.search(raw) or re.search(r"\bor\b", raw, re.I):
        return
    while match := _LEAD.match(raw):
        raw = raw[match.end() :].lstrip()
    # A sentence-final period after an unquoted integer is punctuation.
    # Backtick-quoted and fenced Python still use Python's literal grammar.
    if re.fullmatch(r"[+-]?\d+\.", raw):
        raw = raw[:-1]
    full = _item(raw, fragment[: len(fragment) - len(raw)])
    if full:
        yield full
        return
    if raw.endswith(".") and (full := _item(raw[:-1])):
        yield full
        return
    if (arrow := re.search(r"(?:->|=>|→)\s*([^`\s]+)\s*$", raw)) and re.fullmatch(r"[\w+-]+", arrow[1]):
        yield _item(arrow[1]) or intent._expected(arrow[1])
        return
    # A whole structured value takes precedence over any of its leaves.
    for opening, closing in (("[", "]"), ("{", "}"), ("(", ")")):
        if raw.startswith(opening) and closing in raw:
            token = raw[: raw.rindex(closing) + 1]
            if item := _item(token):
                yield item
                return
    for match in _LITERAL.finditer(raw):
        token = match[0]
        if match.start() and token.startswith("'") and raw[match.start() - 1].isalpha():
            continue
        if match.start() and raw[match.start() - 1] in "([{" and not raw.startswith("`"):
            continue
        if item := _item(token, raw[: match.start()]):
            yield item


def _assertion(raw):
    stmt = intent._statement(raw)
    node = None
    if (
        isinstance(stmt, ast.Assert)
        and isinstance(stmt.test, ast.Compare)
        and len(stmt.test.ops) == 1
        and isinstance(stmt.test.ops[0], (ast.Eq, ast.Is))
    ):
        node = stmt.test.comparators[0]
    elif (
        isinstance(stmt, ast.Expr)
        and isinstance(stmt.value, ast.Call)
        and intent._name(stmt.value.func) in ("assertEqual", "assertIs")
        and len(stmt.value.args) >= 2
    ):
        node = stmt.value.args[1]
    if node is not None:
        return _item(ast.unparse(node))


def _safe(value):
    try:
        contract.validate_expected(value, optional=False)
        return len(contract.wire(value)) <= 2048
    except _ERRORS:
        return False


def _possible_heading(raw):
    # A misspelled expected heading is usable only at the start of the
    # line. Do not fuzzy-match unrelated words or negate a negative cue.
    word = re.match(r"(?i)^ex[a-z]{4,8}(?=\W|$)", raw)
    if not word:
        return None
    typed = word[0].lower()
    target = "expected"
    if len(typed) == len(target) + 1:
        return word if any(typed[:i] + typed[i + 1 :] == target for i in range(len(typed))) else None
    if len(target) == len(typed) + 1:
        return word if any(target[:i] + target[i + 1 :] == typed for i in range(len(target))) else None
    return None


def _downstream(lines, call):
    """Do not compare the output of a method to the object it was called on."""
    root = intent._expression(call)
    if not isinstance(root, ast.Call):
        return False
    name = intent._name(root.func)
    for i, line in enumerate(lines):
        if name not in line or "=" not in line or len(line) > 1600:
            continue
        stmt = intent._statement(line)
        if not (
            isinstance(stmt, ast.Assign)
            and len(stmt.targets) == 1
            and isinstance(stmt.targets[0], ast.Name)
            and isinstance(stmt.value, ast.Call)
            and intent._name(stmt.value.func) == name
        ):
            continue
        result = stmt.targets[0].id
        for following in lines[i + 1 : i + 10]:
            if intent._FENCE.fullmatch(following):
                break
            next_stmt = intent._statement(following)
            if not next_stmt:
                continue
            if any(
                isinstance(node, ast.Name) and node.id == result and isinstance(node.ctx, ast.Store)
                for node in ast.walk(next_stmt)
            ):
                break
            if any(
                isinstance(node, (ast.Attribute, ast.Subscript))
                and isinstance(node.value, ast.Name)
                and node.value.id == result
                for node in ast.walk(next_stmt)
            ):
                return True
    return False


def collect(text, call=""):
    """Bind every option to exact lines in the report. No inference happens here."""
    if not 1 <= len(text) <= 32000 or _SKIP.search(text):
        return [], []
    lines = text.split("\n")
    if call and _downstream(lines, call):
        return [], []
    choices = []
    rejected = []
    section = 0
    end_block = 0

    def add(value, number, end, source):
        if not value or not _safe(value) or len(choices) >= 48:
            return
        excerpt = "\n".join(lines[number - 1 : end])
        if not excerpt.strip() or len(excerpt) > 1200:
            return
        if not any(c["line"] == number and contract.matches(c["expected"], value) for c in choices):
            choices.append(dict(expected=value, line=number, end=end, source=source))

    for n, raw in enumerate(lines, 1):
        if n <= end_block or len(raw) > 1600:
            continue
        s = raw.strip()
        if not s:
            continue
        cleaned = s.strip(" #>*_").strip()
        if _HEADER.fullmatch(cleaned):
            section = n
            continue
        if _OTHER.match(cleaned) or s.startswith(("# ", "##", "**")) and not _CUE.search(cleaned):
            section = 0
        active = section and n - section <= 36
        if (fence := intent._FENCE.fullmatch(s)) and active:
            end = next((k for k in range(n, min(len(lines), n + 25)) if lines[k].strip() == fence[1]), None)
            if end is None:
                continue
            block = "\n".join(lines[n:end])
            if not block.strip() or len(block) > 1200:
                continue
            start = section if end - section <= 26 else n + 1
            if value := _item(block):
                add(value, start, end + 1, "section")
                end_block = end + 1
                continue
            if (
                fence[2].lower() in ("", "text", "txt", "output", "sql", "html", "xml", "markdown", "md")
                and ">>>" not in block
                and "Traceback" not in block
                and not _GUESS.search(block)
                and not re.search(r"(?i)\b(?:or|should|maybe|expected)\b", block)
                and not re.search(
                    r"(?m)^\s*(?:import |from [\w.]+ import |assert |# |[a-zA-Z_]\w*\s*=)", block
                )
            ):
                add(intent._expected(block), start, end + 1, "section")
                end_block = end + 1
                continue
        if intent._FENCE.fullmatch(s):
            continue
        if "assert" in s and (value := _assertion(s)):
            add(value, n, n, "test")
            continue
        if s.startswith((">>> ", "... ", "In [")) or _GUESS.search(s):
            continue
        cue = (
            _CUE.search(s)
            or _possible_heading(s)
            or re.search(
                r"(?i)应该(?:返回|是)|预期(?:结果|输出)?|resultado esperado|résultat attendu|erwartetes ergebnis",
                s,
            )
        )
        if active and s.startswith(("`", "'", '"')) and cue:
            for value in _fragments(s[: cue.start()]):
                add(value, n, n, "section")
        if cue:
            fragment = s[cue.end() :]
            if raw.strip().endswith("?") and not re.search("应该是|预期结果", s):
                continue
            # Do not split inside a quoted string or a Markdown example.
            marker = _INSTEAD.search(_LITERAL.sub(lambda m: "X" * len(m[0]), fragment))
            parts = [fragment[: marker.start()], fragment[marker.end() :]] if marker else [fragment]
            if len(parts) == 2:
                rejected.extend(item for item in _fragments(parts[1]) if _safe(item))
            for item in _fragments(parts[0]):
                add(item, n, n, "correction" if len(parts) == 2 else "statement")
        elif active:
            # Pair expected console lines with their original requests. The
            # chooser still has to select the row matching the approved input.
            if s == "..." or s.startswith(("import ", "from ", "for ", "if ", "return ", "# ")):
                continue
            if value := _item(s):
                add(value, n, n, "section")
            elif not re.search(r"^\w+\s*=|^\w+(?:\.\w+)*\s*\(", s):
                for value in _fragments(s):
                    add(value, n, n, "section")
    return choices, rejected[:24]


if __name__ == "__main__":
    resource.setrlimit(resource.RLIMIT_CPU, (2, 2))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    if sys.platform.startswith("linux"):
        resource.setrlimit(resource.RLIMIT_AS, (256 << 20, 256 << 20))
    try:
        answer = collect(*json.loads(sys.stdin.buffer.read(350001)))
        print(json.dumps(answer, allow_nan=False))
    except _ERRORS:
        print("[[],[]]")

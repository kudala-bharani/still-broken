"""Check which operation a result describes before offering it in the editor.

This parser runs in a disposable, resource-limited interpreter. It never calls
a project function and never compiles or executes a report.
"""

from __future__ import annotations

import ast
import json
from pathlib import Path
import re
import resource
import sys
import textwrap

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workbench import answer_spans as spans, claims, contract, intent

_FOLLOWING = re.compile(
    r"(?i)\b(?:expect(?:ed|ation)?|want|should|desired|correct)\b.{0,150}"
    r"(?:below|following|like this|as follows|output|value|return|text|answer|exception|literal|result|"
    r"behaviou?r|string|sequence|list|dict(?:ionary)?|distribution|response|error|representation)\b"
)
_AMBIGUOUS = re.compile(
    r"(?i)\b(?:undecided|not sure (?:if|which|what)|haven['’]t (?:decided|specified)|"
    r"which (?:one|answer|behavior|rule|result|value|of these) (?:is|should|do)|"
    r"(?:still |currently )?(?:disagree|contradict each other)|conflicting (?:specs?|requirements?|examples?)|"
    r"both (?:are|seem|would be) (?:fine|ok|acceptable|valid)|either (?:is|would be|one)|"
    r"no preference|no (?:single|agreed) (?:answer|expected|result)|"
    r"(?:ignore|discard|don['’]t care about) the return value|(?:input|mutated|in.place) (?:changes?|mutation) only)\b"
)
_FRAGMENT = re.compile(
    r"(?i)\b(?:start(?:s|ing)? with|end(?:s|ing)? with|contain(?:s|ing)?|includes?|"
    r"substring|prefix|suffix|at (?:least|most)|(?:roughly|approximately|approx|around)|"
    r"within \d+|one of|either|except for|(?:message|warning|diagnostic) (?:should|must|needs)|"
    r"(?:error|exception) message|greater than|less than|longer than|shorter than|matches? (?:a|the) pattern)\b"
)
_CONDITIONAL = re.compile(
    r"(?i)\b(?:if (?:i|we|you) |depending on |only (?:when|with|if) |"
    r"(?:set|turned|switched) (?:on|off)|when .{0,30} (?:enabled|disabled))\b"
)
_OMIT = re.compile(
    r"(?i)\b(?:wrong|incorrect|obsolete|outdated|old (?:test|expectation)|"
    r"no longer (?:true|correct|valid)|assertion (?:is|was) (?:invalid|reversed))\b"
)
_QUOTE = re.compile(r"“([^“”\n]{0,600})”|‘([^‘’\n]{0,600})’")
_RAISE = re.compile(r"^\s*with\s+(?:pytest\.raises|self\.assertRaises)\(([A-Z]\w{0,60})\):\s*$")


def _assertion(stmt, call, bound):
    if isinstance(stmt, ast.Assert):
        test = stmt.test
        if not (
            isinstance(test, ast.Compare)
            and len(test.ops) == 1
            and isinstance(test.ops[0], (ast.Eq, ast.Is))
        ):
            return
        pair = (test.left, test.comparators[0])
    elif isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call):
        if claims._path(stmt.value.func) not in ("self.assertEqual", "self.assertIs"):
            return
        pair = stmt.value.args
        if len(pair) != 2 or stmt.value.keywords:
            return
    else:
        return
    # Include reversed equality and a direct literal via a trusted assignment,
    # but never equate a later formatter, a mutated input, or another flag.
    if not any(claims._matches(node, call, bound) for node in pair):
        return
    try:
        return intent._assertion(stmt, call, bound)
    except spans._ERRORS:
        return


def _nearby(lines, index):
    # Parse a complete, straight-line block for multiline string bindings.
    start = next(
        (n for n in range(index - 1, max(-1, index - 36), -1) if intent._FENCE.fullmatch(lines[n])), None
    )
    if start is not None and lines[start].strip().lower().endswith(("python", "py")):
        try:
            statements = ast.parse(textwrap.dedent("\n".join(lines[start + 1 : index]))).body
        except spans._ERRORS:
            statements = None
        if statements is not None:
            if any(
                not isinstance(s, (ast.Import, ast.ImportFrom, ast.Assign, ast.Assert)) for s in statements
            ):
                return None
            return intent._bindings(statements)
    earlier = []
    for raw in reversed(lines[max(0, index - 35) : index]):
        stripped = raw.strip()
        if intent._FENCE.fullmatch(stripped):
            break
        node = intent._statement(stripped)
        if isinstance(node, (ast.Import, ast.ImportFrom, ast.Assign)):
            earlier.append(node)
        elif raw.lstrip().startswith(("with ", "for ", "while ", "if ", "except ", "try:", "else:", "@")):
            return None
        elif stripped and not stripped.startswith("#"):
            break
    return intent._bindings(reversed(earlier))


def _manipulated(lines, call):
    """A projected result, mutable setup or side effect is not the API return."""
    if spans._downstream(lines, call):
        return True
    root = intent._expression(call)
    if not isinstance(root, ast.Call):
        return False
    name = intent._name(root.func)
    for i, raw in enumerate(lines):
        if len(raw) > 1600 or "=" not in raw or name not in raw:
            continue
        row = intent._statement(raw)
        if not (
            isinstance(row, ast.Assign)
            and isinstance(row.value, ast.Call)
            and claims._assigned(row)
            and intent._name(row.value.func) == name
        ):
            continue
        previous = claims._assigned(row)
        for later in lines[i + 1 : i + 10]:
            if intent._FENCE.fullmatch(later):
                break
            stmt = intent._statement(later)
            if not stmt:
                continue
            if claims._assigned(stmt) == previous:
                break
            if not claims._uses(stmt, previous):
                continue
            for step in ast.walk(stmt):
                if (
                    isinstance(step, ast.Call)
                    and claims._uses(step, previous)
                    and claims._path(step.func) not in ("print", "self.assertEqual", "self.assertIs")
                ):
                    return True
                if isinstance(step, (ast.BinOp, ast.FormattedValue, ast.ListComp)) and claims._uses(
                    step, previous
                ):
                    return True
    return False


def _headings(lines):
    adjusted = lines.copy()
    for i, raw in enumerate(lines):
        if len(raw) > 1600:
            adjusted[i] = ""
            continue
        if _QUOTE.search(raw):
            adjusted[i] = _QUOTE.sub(lambda m: repr(m[1] if m[1] is not None else m[2]), raw)
        if not spans._CUE.search(raw) or _OMIT.search(raw) or spans._GUESS.search(raw):
            continue
        next_line = next((s.strip() for s in lines[i + 1 : i + 5] if s.strip()), "")
        headed = raw.strip(" #*_").lower().startswith(("expected ", "desired ", "correct "))
        if (
            intent._FENCE.fullmatch(next_line)
            and (_FOLLOWING.search(raw) or raw.endswith(":"))
            or headed
            and len(raw.split()) <= 5
            and spans._item(next_line)
        ):
            adjusted[i] = "Expected result"
    return adjusted


def _comments(lines, number):
    """Keep one explicitly labeled, uniformly quoted display block."""
    quoted = []
    for row in lines[number : number + 20]:
        match = re.fullmatch(r"\s*#(?: ?)(.*)", row)
        if not match:
            break
        part = match[1]
        if spans._OTHER.match(part) or spans._HEADER.fullmatch(part):
            break
        quoted.append(part)
    if quoted and any(quoted):
        block = "\n".join(quoted).strip("\n")
        if not _AMBIGUOUS.search(block) and not _FRAGMENT.search(block):
            return spans._item(block) or intent._expected(block), number + len(quoted)


def collect(text, source):
    if not source or len(text) > 32000 or len(source) > 8192 or spans._SKIP.search(text):
        return [], []
    lines = text.split("\n")
    call = intent._expression(source)
    if not isinstance(call, (ast.Call, ast.Compare, ast.Attribute, ast.Subscript)):
        return [], []
    adjusted = _headings(lines)
    proposals, denied = spans.collect("\n".join(adjusted), source)
    if _AMBIGUOUS.search(text) or _manipulated(lines, source):
        return [], denied
    extras = []
    variables = set()

    def add(item, start, end, kind):
        if item and spans._safe(item) and len("\n".join(lines[start - 1 : end])) <= 1200:
            extras.append({"line": start, "end": end, "expected": item, "source": kind})

    for i, raw in enumerate(lines):
        if not raw.strip() or len(raw) > 1600:
            continue
        number = i + 1
        if "assert" in raw:
            stmt = intent._statement(raw)
            names = _nearby(lines, i)
            if names is not None and not _OMIT.search(raw):
                add(_assertion(stmt, call, names), number, number, "test")
        if (raise_match := _RAISE.fullmatch(raw)) and i + 1 < len(lines):
            body = intent._statement(lines[i + 1])
            if isinstance(body, ast.Expr) and claims._matches(body.value, call, _nearby(lines, i) or {}):
                add({"status": "exception", "exception": raise_match[1]}, number, number + 1, "test")
        if "=" in raw:
            if name := claims._assigned(intent._statement(raw)):
                variables.add(name)
        if raw.lstrip().startswith("#") and spans._HEADER.fullmatch(raw.strip(" #")):
            if candidate := _comments(lines, number):
                add(candidate[0], number, candidate[1], "section")
        if spans._CUE.search(raw) and re.search(r"(?i)\b(?:be|return|yield) empty\b", raw):
            if (
                isinstance(call, ast.Call)
                and isinstance(call.func, ast.Name)
                and call.func.id in ("list", "str", "tuple")
            ):
                value = {"list": [], "str": "", "tuple": {"$kind": "tuple", "items": []}}[call.func.id]
                add(intent._expected(value), number, number, "statement")
    pool = []
    for row in [*(r for r in proposals if r["source"] != "test"), *extras]:
        value, start, end = row["expected"], row["line"], row["end"]
        excerpt = "\n".join(lines[start - 1 : end])
        if len(excerpt) > 1200:
            continue
        # Avoid treating function names like .contains() or the following
        # sentence about the current output as a partial requested result.
        if row["source"] != "test":
            context = re.split(
                r"(?i)\.\s+(?:today|the actual|currently|instead|right now)\b", excerpt, maxsplit=1
            )[0]
            context = intent._masked(context)
            if _FRAGMENT.search(context) or _CONDITIONAL.search(context):
                continue
        if any(contract.matches(value, item) for item in denied):
            continue
        if value["status"] == "ok":
            actual = value["value"]
            if type(actual) is str and actual in variables and f"`{actual}`" in excerpt:
                continue
            if isinstance(call, ast.Call) and isinstance(call.func, ast.Name):
                # An explicitly displayed str() returns text even when the
                # fenced representation looks like a Python container.
                if call.func.id == "str" and type(actual) is not str and start < end:
                    block = lines[start : end - 1]
                    while block and not block[0].strip():
                        block = block[1:]
                    if block and intent._FENCE.fullmatch(block[0]):
                        row = dict(row, expected=intent._expected("\n".join(block[1:]).strip("\n")))
                        value = row["expected"]
                        actual = value["value"]
                required = {"list": list, "len": int, "str": str, "bool": bool, "sorted": list}.get(
                    call.func.id
                )
                if required and type(actual) is not required:
                    continue
        if not any(r["line"] == start and contract.matches(r["expected"], value) for r in pool):
            pool.append(row)
    if len(pool) > 32:
        return [], denied
    # Contradictory answers for a single call need an explicit resolution.
    unique = {contract.identity(row["expected"]) for row in pool}
    if len(unique) > 1:
        if re.search(
            r"(?i)\b(?:same (?:call|input)|specifications?|conflict|no preference|"
            r"which (?:one|result)|not sure|depends on|old (?:behaviou?r|test|rule))\b",
            text,
        ):
            return [], denied
    return pool, denied


if __name__ == "__main__":
    resource.setrlimit(resource.RLIMIT_CPU, (2, 2))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    if sys.platform.startswith("linux"):
        resource.setrlimit(resource.RLIMIT_AS, (256 << 20, 256 << 20))
    try:
        print(json.dumps(collect(*json.loads(sys.stdin.buffer.read(350001))), allow_nan=False))
    except (*spans._ERRORS, IndexError):
        print("[[],[]]")

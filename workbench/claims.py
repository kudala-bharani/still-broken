"""Read requests for one already-grounded operation.

Run only as a resource-limited parser. Never imports the project, evaluates a
snippet or accepts executable text from the report. A finding can attach a
literal, withdraw a misplaced expectation or select from fixed observations.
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

from workbench import intent

_HEADER = re.compile(
    r"(?i)^\s*(?:#{1,6}\s*|\*{1,2})?(?:expected(?: (?:result|output|value|behaviou?r|response))?"
    r"|what should happen|desired (?:result|output|behaviou?r))\s*[:.]?\*{0,2}\s*:?\s*$"
)
_UNCERTAIN = re.compile(
    r"(?i)\b(?:maybe|possibly|if possible|perhaps|by design|intentional(?:ly)?|acceptable"
    r"|unless|alternatively|instead|not (?:expected|supposed|intended)|need not|shouldn['’]t)\b"
)
_ROUNDTRIP = re.compile(
    r"(?ix)\b(?:round[ -]?trip(?:ping)?\s+(?:is\s+not|isn['’]t|should\s+be|must\s+be)\s+lossless"
    r"|round[ -]?trip(?:ping)?\s+(?:should|must)\s+(?:preserve|return|keep)\s+"
    r"(?:the\s+)?(?:original|exact|identical|same)\s+(?:input|text|string|whitespace|spacing)"
    r"|(?:should|must)\s+round[ -]?trip\s+(?:exactly|losslessly|unchanged))\b"
)
_REFUSE_ROUNDTRIP = re.compile(
    r"(?i)\b(?:lossy|normaliz\w*|normalis\w*|can\s+(?:change|drop)|not\s+(?:required|necessary)"
    r"|needn['’]t|do(?:es)?\s+not\s+(?:need|have)\s+to|semantically|except\s+for|only\s+if"
    r"|may\s+(?:change|drop)|is\s+fine|isn['’]t\s+(?:required|necessary)|should\s+not)\b"
)
_COPY_NOUN = re.compile(
    r"(?i)\b(?:the |a )?(dict(?:ionary)?|tuple|list|set)\s+(?:(?:is|gets|should be|must be)\s+"
    r"(?:deep[ -]?)?copied|can be (?:deep[ -]?)?copied)\b"
)
_LABEL = re.compile(r"^\s*#\s*\(([a-zA-Z0-9]{1,4})\)\s+")
_BULLET = re.compile(r"^\s*[-*]\s+\(([a-zA-Z0-9]{1,4})\)\s+`([^`\r\n]+)`(?:[.:]\s*([^\r\n]*))?$")
_PAIRS = {
    ("load", "dump"),
    ("loads", "dumps"),
    ("parse", "dump"),
    ("parse", "dumps"),
    ("parse", "serialize"),
    ("parse", "render"),
    ("parse", "stringify"),
    ("deserialize", "serialize"),
    ("decode", "encode"),
    ("encode", "decode"),
    ("read", "write"),
    ("from_string", "to_string"),
    ("from_json", "to_json"),
}


def _single(call, name):
    return (
        isinstance(call, ast.Call)
        and isinstance(call.func, ast.Name)
        and call.func.id == name
        and len(call.args) == 1
        and not call.keywords
    )


def _path(node):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        prefix = _path(node.value)
        if prefix:
            return f"{prefix}.{node.attr}"
    return ""


def _bind(node, name):
    return (
        isinstance(node, ast.Assign)
        and len(node.targets) == 1
        and isinstance(node.targets[0], ast.Name)
        and node.targets[0].id == name
    )


def _matches(source, wanted, bindings, depth=0):
    """Use exact Python types, including True versus 1. Expand only fixed local names."""
    if depth > 24:
        return False
    if isinstance(source, ast.Name):
        if source.id in bindings:
            return _matches(bindings[source.id], wanted, bindings, depth + 1)
        return isinstance(wanted, (ast.Name, ast.Attribute)) and source.id == intent._name(wanted)
    if type(source) is not type(wanted):
        return False
    if isinstance(source, ast.AST):
        return all(
            _matches(getattr(source, key), getattr(wanted, key), bindings, depth + 1)
            for key in source._fields
        )
    if isinstance(source, list):
        return len(source) == len(wanted) and all(
            _matches(a, b, bindings, depth + 1) for a, b in zip(source, wanted)
        )
    return source == wanted


def _sections(lines, line):
    prose = []
    fence = ""
    begin = 0
    block = None
    for n, raw in enumerate(lines, 1):
        if fence:
            if raw.strip() == fence:
                if begin <= line < n:
                    block = (begin, n)
                fence = ""
        elif found := intent._FENCE.fullmatch(raw):
            fence = found[1]
            begin = n + 1
        elif not raw.lstrip().startswith((">>> ", "... ")):
            prose.append((n, raw.strip()))
    return prose, block


def _finding(method, basis, value=None):
    if not basis or len(basis) > 600:
        return None
    return {"method": method, "basis": basis, "expected": value}


def _exact(text, call, line, headers, stmt, wanted):
    # Restore only the contents of one specifically requested output fence.
    # Reusing other console output would let an actual result supply intent.
    if len(headers) != 1 or headers[0] <= line:
        return None
    lines = text.split("\n")
    start = headers[0]
    while start < len(lines) and not lines[start].strip():
        start += 1
    if start >= len(lines) or not re.match(r"^\s*(?:`{3,}|~{3,})(?:text|json)\s*$", lines[start], re.I):
        return None
    if not _matches(intent._display(stmt), wanted, {}):
        return None
    if isinstance(stmt, ast.Expr) and _single(stmt.value, "print"):
        # print() erases Python types. Match the requested display, never
        # recover an integer, list, exception or Boolean from its appearance.
        fence = intent._FENCE.fullmatch(lines[start])
        if (
            not fence
            or fence[2].lower() != "text"
            or start + 2 >= len(lines)
            or lines[start + 2].strip() != fence[1]
        ):
            return None
        if any(raw.strip() and not intent._FENCE.fullmatch(raw) for raw in lines[line : headers[0] - 1]):
            return None
        if any(
            re.search(r"\b(?:print|str)\s*=|\b(?:import|as)\s+(?:str|print)\b", row) for row in lines[:line]
        ):
            return None
        if any(raw.strip() for raw in lines[start + 3 :]):
            return None
        displayed = lines[start + 1]
        if (
            not displayed.strip()
            or _UNCERTAIN.search(displayed)
            or re.search(r"(?i)\b(?:or|instead|maybe|exception|traceback)\b", displayed)
        ):
            return None
        return _finding(
            "printed", "\n".join(lines[headers[0] - 1 : start + 3]), intent._expected(displayed)
        )
    item, basis = intent._resolve(text, call, line)
    if item and basis.startswith(lines[headers[0] - 1].strip()) and lines[start].strip() in basis:
        return _finding("verbatim", basis, item)


def _identity(call, stmt, prose, headers, lines):
    if (
        headers
        or not isinstance(call, ast.Call)
        or len(call.args) != 1
        or call.keywords
        or not isinstance(stmt, ast.Expr)
        or not _matches(intent._display(stmt), call, {})
    ):
        return None
    inner = call.args[0]
    if not isinstance(inner, ast.Call) or len(inner.args) != 1 or inner.keywords:
        return None
    left, _, reader = _path(inner.func).rpartition(".")
    right, _, writer = _path(call.func).rpartition(".")
    if not left or left != right or (reader, writer) not in _PAIRS:
        return None
    arg = inner.args[0]
    if not isinstance(arg, ast.Constant) or type(arg.value) is not str or not 1 <= len(arg.value) <= 4096:
        return None
    if sum(1 for raw in lines if re.search(r"\b" + re.escape(writer) + r"\s*\(\s*[^)\s]", raw)) != 1:
        return None
    article = "\n".join(raw for _, raw in prose)
    if (
        _UNCERTAIN.search(article)
        or _REFUSE_ROUNDTRIP.search(article)
        or re.search(r"(?i)\b(?:expect(?:ed|ing)?|should return|should raise|or else)\b", article)
    ):
        return None
    quotes = [raw for _, raw in prose if _ROUNDTRIP.search(raw)]
    if len(quotes) == 1 and "?" not in quotes[0] and not re.search(r"(?i)\b(?:if|or)\b", quotes[0]):
        return _finding("identity", quotes[0], intent._expected(arg.value))


def _assigned(stmt):
    return (
        stmt.targets[0].id
        if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1 and isinstance(stmt.targets[0], ast.Name)
        else None
    )


def _uses(stmt, name):
    return any(
        isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load) and n.id == name for n in ast.walk(stmt)
    )


def _consumed(stmt, lines, line):
    """A later computation using an intermediate value needs its own contract."""
    name = _assigned(stmt)
    if not name:
        return None
    for raw in lines[line : line + 14]:
        if intent._FENCE.fullmatch(raw):
            break
        next_stmt = intent._statement(raw)
        if not next_stmt or isinstance(next_stmt, ast.Assert):
            continue
        if _bind(next_stmt, name):
            break
        if isinstance(next_stmt, (ast.Expr, ast.Assign)) and _uses(next_stmt, name):
            value = intent._display(next_stmt)
            if value is None or isinstance(value, ast.Name):
                break
            if isinstance(value, (ast.Call, ast.Subscript, ast.Attribute)):
                return _finding("intermediate", raw.strip())


def _copy(stmt, wanted, body, line, prose, headers, lines):
    name = _assigned(stmt)
    if not name or not _matches(stmt.value, wanted, {}) or not body:
        return None
    k = next((i for i, row in enumerate(body) if row.lineno == line), None)
    if k is None or k + 2 != len(body):
        return None
    if any(not isinstance(s, (ast.Import, ast.ImportFrom)) for s in body[:k]):
        return None
    imports = [a for s in body[:k] for a in s.names]
    names = [a.asname or a.name.split(".")[0] for a in imports]
    if (
        name == "copy"
        or names.count("copy") != 1
        or "*" in names
        or not any(
            isinstance(s, ast.Import) and any(a.name == "copy" and a.asname is None for a in s.names)
            for s in body[:k]
        )
    ):
        return None
    last = body[k + 1]
    if not isinstance(last, ast.Expr):
        return None
    value = last.value
    if (
        not isinstance(value, ast.Call)
        or _path(value.func) != "copy.deepcopy"
        or value.keywords
        or len(value.args) != 1
        or not isinstance(value.args[0], ast.Name)
        or value.args[0].id != name
    ):
        return None
    basis = lines[last.lineno - 1].strip()
    if len(headers) == 1 and headers[0] > last.lineno:
        after = [raw for n, raw in prose if n > headers[0] and raw]
        if after and (noun := _COPY_NOUN.search(after[0])) and not _UNCERTAIN.search(" ".join(after)):
            if not re.search(
                r"(?i)\b(?:or|but not|not copied|fails?|raise\w*|if|should not)\b", " ".join(after)
            ):
                return _finding(
                    "copy", after[0], intent._expected(noun[1].lower().replace("dictionary", "dict"))
                )
    return _finding("copy", basis)


def _projection(node, wanted, bound):
    if (
        isinstance(node, ast.Subscript)
        and isinstance(node.slice, ast.Constant)
        and type(node.slice.value) is int
        and node.slice.value == 0
        and _matches(node.value, wanted, bound)
    ):
        return "first"
    for name in ("str", "list", "len"):
        if _single(node, name) and _matches(node.args[0], wanted, bound):
            return name
    return None


def _labeled(lines, headers, element):
    if len(headers) != 1 or not isinstance(element, ast.Constant) or type(element.value) is not str:
        return None
    label = _LABEL.match(lines[element.lineno - 2]) if element.lineno >= 2 else None
    if not label or headers[0] <= element.lineno:
        return None
    # Only the first list belongs to this heading. A later implementation
    # discussion can reuse the same item letters.
    found = []
    topic = re.compile(r"^\s*[-*]\s+\(" + re.escape(label[1]) + r"\)")
    bullets = False
    for raw in lines[headers[0] :]:
        if not raw.strip():
            if bullets:
                break
            continue
        if not raw.lstrip().startswith(("- ", "* ")):
            return None
        bullets = True
        if topic.match(raw):
            found.append(raw)
    if sum(bool((item := _LABEL.match(raw)) and item[1] == label[1]) for raw in lines) != 1:
        return None
    if len(found) != 1:
        return None
    match = _BULLET.fullmatch(found[0])
    if (
        not match
        or match[2] != element.value
        or _UNCERTAIN.search(found[0])
        or re.search(r"(?i)\b(?:or|maybe|not|if|rather|instead)\b", match[3] or "")
    ):
        return None
    return _finding("first", found[0].strip(), intent._expected(element.value))


def _type_label(expr, variable):
    """Require an explicit type display plus the reporter's conditional expected type."""
    if not (
        isinstance(expr, ast.Expr)
        and isinstance(expr.value, ast.Call)
        and _path(expr.value.func) == "print"
        and not expr.value.keywords
    ):
        return None
    args = expr.value.args
    if not any(
        isinstance(a, ast.Attribute)
        and a.attr == "__name__"
        and _single(a.value, "type")
        and isinstance(a.value.args[0], ast.Name)
        and a.value.args[0].id == variable
        for a in args
    ):
        return None
    for part in args:
        if not (
            isinstance(part, ast.IfExp)
            and isinstance(part.test, ast.UnaryOp)
            and isinstance(part.test.op, ast.Not)
            and isinstance(part.body, ast.Constant)
            and type(part.body.value) is str
            and isinstance(part.orelse, ast.Constant)
            and part.orelse.value == ""
        ):
            continue
        condition = part.test.operand
        if (
            not isinstance(condition, ast.Call)
            or _path(condition.func) != "isinstance"
            or len(condition.args) != 2
            or condition.keywords
            or not isinstance(condition.args[0], ast.Name)
            or condition.args[0].id != variable
        ):
            continue
        label = re.fullmatch(r"\s*\(?[Ee]xpected\s*:\s*([A-Za-z]\w{0,59})\)?\s*", part.body.value)
        if label and _path(condition.args[1]).split(".")[-1] == label[1]:
            return label[1]


def _loop(body, wanted, line, lines, headers):
    loops = [s for s in body if isinstance(s, ast.For)]
    if len(loops) != 1:
        return None
    loop = loops[0]
    if not isinstance(loop.target, ast.Name) or loop.orelse or body[-1] != loop:
        return None
    name = loop.target.id
    seq = loop.iter
    supplied = []
    if isinstance(seq, ast.Name):
        supplied = [s for s in body if _bind(s, seq.id)]
        if len(supplied) != 1 or body[-2] != supplied[0]:
            return None
        seq = supplied[0].value
    if not isinstance(seq, (ast.List, ast.Tuple)) or not 1 <= len(seq.elts) <= 40:
        return None
    prohibited = {"type", "str", "list", "len", "isinstance", "print"}
    if name in prohibited or any(_assigned(s) in prohibited | {name} for s in supplied):
        return None
    prohibited.add(name)
    for statement in body[:-1]:
        if statement in supplied:
            continue
        if isinstance(statement, (ast.Import, ast.ImportFrom)):
            if any(
                a.name == "*" or (a.asname or a.name.split(".")[0]) in prohibited for a in statement.names
            ):
                return None
        elif not (
            isinstance(statement, ast.Expr)
            and isinstance(statement.value, ast.Call)
            and _path(statement.value.func) == "logging.disable"
        ):
            return None
    if not all(isinstance(v, ast.Constant) and type(v.value) in (str, int, float, bool) for v in seq.elts):
        return None
    chosen = [v for v in seq.elts if v.lineno == line]
    if len(chosen) != 1 or sum(_matches(v, chosen[0], {}) for v in seq.elts) != 1:
        return None
    element = chosen[0]
    bound = {name: element}
    if len(loop.body) == 1:
        output = loop.body[0]
        if (
            not isinstance(output, ast.Expr)
            or not _single(output.value, "print")
            or not _uses(output, name)
        ):
            return None
        method = _projection(output.value.args[0], wanted, bound)
        if method:
            if method == "first" and (result := _labeled(lines, headers, element)):
                return result
            return _finding(method, lines[output.lineno - 1].strip())
    # Permit a guard that simply skips failed parses. Success still has to
    # come from the selected row and the very next statement must display it.
    start = 0
    if (
        isinstance(loop.body[0], ast.Expr)
        and _single(loop.body[0].value, "print")
        and isinstance(loop.body[0].value.args[0], ast.Name)
        and loop.body[0].value.args[0].id == name
    ):
        start += 1
    if len(loop.body) <= start + 1:
        return None
    first, display = loop.body[start : start + 2]
    if isinstance(first, ast.Try):
        if (
            first.orelse
            or first.finalbody
            or len(first.body) != 1
            or any(not isinstance(h.body[-1], ast.Continue) for h in first.handlers)
        ):
            return None
        first = first.body[0]
    variable = _assigned(first)
    if (
        not variable
        or variable in prohibited
        or not _uses(first, name)
        or not _matches(first.value, wanted, bound)
    ):
        return None
    if kind := _type_label(display, variable):
        return _finding("typename", lines[display.lineno - 1].strip(), intent._expected(kind))


def resolve(text, typed, call, line, has_expected, guarded):
    lines = text.split("\n")
    if not 1 <= line <= len(lines) or not typed.split("\n")[line - 1].strip():
        return None
    prose, block = _sections(lines, line)
    headers = [n for n, raw in prose if _HEADER.fullmatch(raw)]
    wanted = intent._expression(call)
    stmt = intent._statement(lines[line - 1])
    if not isinstance(wanted, ast.Call) or isinstance(stmt, ast.Assert):
        return None
    if has_expected:
        return _consumed(stmt, lines, line)
    if guarded:
        return None
    if block:
        start, end = block
        source = textwrap.dedent("\n".join(lines[start - 1 : end - 1]))
        try:
            body = ast.increment_lineno(ast.parse(source), start - 1).body
        except SyntaxError:
            body = []
        if found := _copy(stmt, wanted, body, line, prose, headers, lines) or _loop(
            body, wanted, line, lines, headers
        ):
            return found
    if _consumed(stmt, lines, line):
        return None
    return _identity(wanted, stmt, prose, headers, lines) or _exact(text, call, line, headers, stmt, wanted)


if __name__ == "__main__":
    resource.setrlimit(resource.RLIMIT_CPU, (2, 2))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    if sys.platform.startswith("linux"):
        resource.setrlimit(resource.RLIMIT_AS, (256 << 20, 256 << 20))
    try:
        reply = resolve(*json.loads(sys.stdin.buffer.read(900001)))
        print(json.dumps(reply, allow_nan=False))
    except (ValueError, TypeError, OverflowError, SyntaxError, RecursionError, IndexError):
        print("null")

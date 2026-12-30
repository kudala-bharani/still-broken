"""Call-specific evidence for desired behavior. Report syntax is never evaluated.

The caller supplies a grounded expression and a one-based line. Only this
module's disposable parser reads untrusted Python syntax. A model suggestion
cannot resolve conflicting statements or turn an observation into a request.
"""

from __future__ import annotations

import ast
import io
import json
from pathlib import Path
import re
import subprocess
import sys
import tokenize

if __name__ == "__main__":
    # -I excludes the current directory. Add only the trusted application root.
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workbench.contract import matches, validate_expected
from workbench.expressions import _literal

_LIMIT = 600
_NONE = (None, "")
_SYNTAX_ERRORS = (ValueError, TypeError, SyntaxError, OverflowError, RecursionError)


def resolve(text: str, call: str, line: int, proposed: dict | None = None) -> tuple[dict | None, str]:
    """Resolve one call from the report alone. The proposal has no evidentiary weight."""
    if (
        type(text) is not str
        or not 1 <= len(text) <= 32000
        or type(call) is not str
        or not 1 <= len(call) <= 32000
        or type(line) is not int
        or not 1 <= line <= text.count("\n") + 1
    ):
        return _NONE
    try:
        proc = subprocess.run(
            [sys.executable, "-IBS", "-X", "utf8", str(Path(__file__).resolve())],
            input=json.dumps([text, call, line], ensure_ascii=False).encode(),
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env={"LANG": "C", "PATH": "/usr/bin:/bin"},
            check=True,
            timeout=3,
        )
        item, basis = json.loads(proc.stdout)
        if item is None:
            return _NONE
        validate_expected(item, optional=False)
        if type(basis) is str and 1 <= len(basis.strip()) <= len(basis) <= _LIMIT and basis in text:
            return item, basis
    except (OSError, subprocess.SubprocessError, *_SYNTAX_ERRORS):
        pass
    return _NONE


def _expected(value):
    return {"status": "ok", "value": value}


def _expression(source):
    try:
        return ast.parse(source.strip(), mode="eval").body
    except _SYNTAX_ERRORS:
        return None


def _source(line):
    return re.sub(r"^(?:>>>|In \[\d+\]:)\s+", "", line.strip())


def _statement(line):
    source = _source(line)
    if len(source) > 5000:
        return None
    try:
        statements = ast.parse(source).body
    except _SYNTAX_ERRORS:
        return None
    return statements[0] if len(statements) == 1 else None


def _name(node):
    if isinstance(node, ast.Name):
        return node.id
    return node.attr if isinstance(node, ast.Attribute) else ""


def _bindings(statements):
    """Compare aliases in a straight-line example. Never evaluate or expand assignments."""
    bound = {}
    for stmt in statements:
        if (
            isinstance(stmt, ast.Assign)
            and len(stmt.targets) == 1
            and isinstance(stmt.targets[0], ast.Name)
        ):
            bound[stmt.targets[0].id] = stmt.value
        elif isinstance(stmt, (ast.Import, ast.ImportFrom)):
            for alias in stmt.names:
                if alias.asname:
                    module = stmt.module + "." if isinstance(stmt, ast.ImportFrom) and stmt.module else ""
                    bound[alias.asname] = _expression(module + alias.name)
        elif stmt and not isinstance(stmt, (ast.Expr, ast.Assert)):
            bound.clear()
    return bound


def _same(source, call, bound, depth=0):
    """Require the same projection and typed inputs, allowing a short public name."""
    if depth > 24:
        return False
    if isinstance(source, ast.Name):
        if source.id in bound:
            return _same(bound[source.id], call, bound, depth + 1)
        return source.id == _name(call)
    if type(source) is not type(call):
        return False
    if isinstance(source, ast.AST):
        return all(_same(getattr(source, k), getattr(call, k), bound, depth + 1) for k in source._fields)
    if isinstance(source, list):
        return len(source) == len(call) and all(_same(a, b, bound, depth + 1) for a, b in zip(source, call))
    return source == call


def _display(stmt):
    if not isinstance(stmt, (ast.Assign, ast.Expr)):
        return None
    node = stmt.value
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "print":
        if isinstance(stmt, ast.Expr) and len(node.args) == 1 and not node.keywords:
            return node.args[0]
        return None
    return node if isinstance(node, (ast.Call, ast.Subscript, ast.Attribute, ast.Compare)) else None


def _assertion(stmt, call, bound):
    if isinstance(stmt, ast.Assert):
        test = stmt.test
        if isinstance(call, ast.Compare) and _same(test, call, bound):
            return _expected(True)
        if (
            not isinstance(test, ast.Compare)
            or len(test.ops) != 1
            or not isinstance(test.ops[0], (ast.Eq, ast.Is))
        ):
            return None
        left, right = test.left, test.comparators[0]
        identity = isinstance(test.ops[0], ast.Is)
    elif isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call):
        check = stmt.value
        if (
            not isinstance(check.func, ast.Attribute)
            or not isinstance(check.func.value, ast.Name)
            or check.func.value.id != "self"
            or check.func.attr not in ("assertEqual", "assertIs")
            or len(check.args) != 2
            or check.keywords
        ):
            return None
        left, right = check.args
        identity = check.func.attr == "assertIs"
    else:
        return None
    for tested, other in [(left, right), (right, left)]:
        if _same(tested, call, bound):
            value = _literal(other, {})
            if not identity or value is None or type(value) is bool:
                return _expected(value)
    return None


# Mask quoted cues without changing offsets. A Markdown code span can be an
# output after a cue, but never supplies a cue merely by containing the word.
_QUOTED = re.compile(r"""(?<!\w)'(?:\\.|[^\\'\n])*'|"(?:\\.|[^\\"\n])*"|[“‘][^”’\n]*[”’]|`[^`\n]*`""")
_MULTILINE = re.compile(r"""(?s)('''|"{3}).*?(?:\1|\Z)""")
_TICK = re.compile(r"`([^`\n]+)`")
_FENCE = re.compile(r"^\s*(`{3,}|~{3,})\s*([\w.+-]*)\s*$")
_CUE = re.compile(
    r"(?i)\b(?:expect(?:ed|ing)?|should|must|ought to|desired|intended|want(?:ed)?|instead of|rather than)\b"
)
_NEGATIVE = re.compile(
    r"(?i)\b(?:not|never|no|[a-z]+n['’]t|maybe|perhaps|unsure|whether|incorrectly|if|unless|why|"
    r"does|did|seems?|used to|formerly|previously|or|alternatively)\b[^.;!?]*$|\bas\s+$"
)
_LOG = re.compile(
    r"(?i)\b(?:\w*(?:error|exception)|traceback|unexpected failure|actual|output|message|logs?|docs?|"
    r"example)\b(?:\s+\w+){0,4}\s*(?::|says|shows|reads|contains)\s*$"
)
_ALTERNATIVE = re.compile(r"(?i)\b(?:or|possibly|maybe|alternatively|perhaps)\b")
_FILLER = re.compile(
    r"(?i)(?:it|this|to|be|is|was|the|an?|output|behavior|behaviour|value|result|of|text|string|"
    r"both|each|all|return(?:s|ing)?|raises?|raising|produce|display|get|give|equal|yield)\b\s*"
)
_ERROR = re.compile(
    r"(?:[A-Z][A-Za-z0-9_]*(?:Error|Exception|Warning)|Exception|StopIteration|SystemExit)\Z"
)
_GROUP = re.compile(r"(?i)\b(?:both|all|each|every)\b")
_ACTUAL = re.compile(
    r"(?i)\b(?:got|gets?|returns?|returned|received|gives?|produces?|raised?|raises|observed|actual|prints?|printed|saw|displays?)\b"
)
_HEAD = re.compile(
    r"(?i)^[#*\s-]*(?:expected|desired|intended)(?: (?:behavior|behaviour|output|result|results|value))?\s*[:*]*\s*(?:\(\d+\.\d+[^)]*\))?\s*$"
)
_APPEARANCE = re.compile(r"(?i)\b(?:text|string|display|render|produce|format|read|output)\b")
_CALL = re.compile(r"(?<![\w.])(?:[a-zA-Z_]\w*\.)*[a-zA-Z_]\w*(?=\()")


def _masked(source):
    return _QUOTED.sub(lambda m: " " * len(m[0]), source)


def _references(fragment):
    """Only expression references outside prose quotations can name a subject."""
    masked = _masked(fragment)
    refs = []
    for token in _QUOTED.finditer(fragment):
        match = _TICK.fullmatch(token[0])
        if match:
            node = _expression(match[1])
            if isinstance(node, (ast.Call, ast.Subscript)):
                refs.append((token.start(), node))
    end = 0
    for match in _CALL.finditer(masked):
        if match.start() < end:
            continue
        end = match.end()
        while end < len(fragment) and fragment[end] in "([":
            part = _atom(fragment[end:])
            if not part:
                break
            end += len(part)
            method = re.match(r"\.\w+(?=\()", fragment[end:])
            if method:
                end += method.end()
        node = _expression(fragment[match.start() : end])
        if isinstance(node, (ast.Call, ast.Subscript)):
            refs.append((match.start(), node))
    return [node for _, node in sorted(refs, key=lambda pair: pair[0])]


def _read_value(raw, prefix=""):
    """A single complete Python literal, JSON literal or requested exception."""
    raw = raw.strip()
    tick = _TICK.fullmatch(raw)
    token = tick[1] if tick else raw
    raises = re.search(r"(?i)\brais(?:e[sd]?|ing)\b", prefix)
    if raises or _ERROR.fullmatch(token):
        if re.search(r"(?i)\b(?:return|returning|produce|display|string|text)\b", prefix):
            return None
        if re.fullmatch(r"[A-Z][A-Za-z0-9_]{0,79}", token) and token != "Error":
            return {"status": "exception", "exception": token}
        return None
    empty = {
        "empty string": "",
        "empty list": [],
        "empty dict": {},
        "empty dictionary": {},
        "empty tuple": {"$kind": "tuple", "items": []},
    }
    if not tick and token.lower() in empty:
        return _expected(empty[token.lower()])
    if tick and re.search(r"(?i)\b(?:text|string)\b", prefix) and re.fullmatch(r"[\w .,!?:+-]+", token):
        return _expected(token)
    node = _expression(token)
    if node and (not isinstance(node, ast.Tuple) or token.startswith("(")):
        try:
            return _expected(_literal(node, {"true": True, "false": False, "null": None}))
        except _SYNTAX_ERRORS:
            pass
    # Unquoted formatted displays can have units or thousands separators.
    # Reject arbitrary code, identifiers and arithmetic in Markdown spans.
    if tick and not re.search(r"(?i)\b(?:and|or|to|if|else|not)\b", token):
        if (
            re.fullmatch(r"[+-]?\d{1,3}(?:,\d{3})+(?:\.\d+)?", token)
            and _APPEARANCE.search(prefix)
            or re.fullmatch(r"[+-]?\d+(?:\.\d+)?(?: x 10[⁰¹²³⁴⁵⁶⁷⁸⁹⁻]+)? [^\W\d_]\w*", token)
        ):
            return _expected(token)
    return None


def _atom(source):
    """Find the end of one literal, without accepting an expression prefix."""
    special = re.match(r"(?i)`[^`]+`|empty (?:string|list|dictionary|dict|tuple)\b", source)
    if special:
        return special[0]
    tokens = tokenize.generate_tokens(io.StringIO(source).readline)
    try:
        first = next(tokens)
        if first.string in ("+", "-"):
            first = next(tokens)
            if first.type != tokenize.NUMBER:
                return ""
        # Outside code spans a sentence-ending dot is punctuation, not a
        # request to turn an integer into a floating point result.
        if first.type == tokenize.NUMBER and first.string.endswith("."):
            return source[: first.end[1] - 1]
        if first.type in (tokenize.STRING, tokenize.NUMBER, tokenize.NAME):
            return source[: first.end[1]]
        if first.string in ("[", "{", "("):
            depth = 1
            for token in tokens:
                if token.string in ("[", "{", "("):
                    depth += 1
                if token.string in ("]", "}", ")"):
                    depth -= 1
                    if not depth:
                        return source[: token.end[1]]
    except (StopIteration, tokenize.TokenError, SyntaxError):
        pass
    return ""


def _complete(tail):
    """Reject a prefix of a version, arithmetic expression, alternative or condition."""
    masked = _masked(tail)
    if _ALTERNATIVE.search(re.split(r"(?i)\b(?:because|since)\b", masked, 1)[0]):
        return False
    if re.match(r"(?i)^\s*,?\s*but\b", tail) and not _ACTUAL.search(masked):
        return False
    return bool(
        re.match(
            r"(?i)^(?:\s+(?:minutes?|seconds?|hours?|days?|items?))?\s*"
            r"(?:$|[.!](?:\s|$)|[,;]?\s*(?:but|instead|rather than|not|because|since|actual(?:ly)?|got|which|the same)\b)",
            tail,
        )
    )


def _inline(line):
    masked = _masked(line)
    for cue in _CUE.finditer(masked):
        before = re.split(r"(?i)[.;!?]\s+|,\s*but\s+", masked[: cue.start()])[-1]
        if _NEGATIVE.search(before) or _LOG.search(before):
            continue
        if cue[0].lower() in ("instead of", "rather than"):
            if _CUE.search(before) or not _ACTUAL.search(before):
                continue
        rest = line[cue.end() :].lstrip(" *:=")
        subject = _TICK.match(rest)
        if (
            subject
            and re.match(r"(?i)^\s+(?:to|should)\b", rest[subject.end() :])
            and _references(subject[0])
        ):
            rest = rest[subject.end() :].lstrip()
        for _ in range(8):
            word = _FILLER.match(rest)
            if not word:
                break
            rest = rest[word.end() :].lstrip(" *:=")
        prefix = line[cue.start() : len(line) - len(rest)]
        values = []
        while rest and len(values) <= 12:
            token = _atom(rest)
            if not token:
                break
            item = _read_value(token, prefix)
            if not item:
                break
            values.append(item)
            rest = rest[len(token) :]
            target = re.match(r"(?i)\s+(?:for|from)\s+`[^`]+`", rest)
            if _complete(rest) or target and _references(target[0]):
                end = len(line) - len(rest)
                if target:
                    end += target.end()
                yield values, line[cue.start() : end], cue.start()
                break
            if not rest.startswith(",") or not token.startswith("`"):
                break
            rest = rest[1:].lstrip()


def _fenced_value(lines, index, call, bound):
    """Read an explicitly labeled block. Keep its label and original newlines."""
    start = index + 1
    while start < len(lines) and not lines[start].strip():
        start += 1
    if start >= len(lines):
        return
    fence = _FENCE.match(lines[start])
    if fence:
        if fence[2].lower() not in ("", "text", "json", "python", "py"):
            return
        start += 1
        end = start
        while end < min(len(lines), start + 24) and lines[end].strip() != fence[1]:
            end += 1
        if end == len(lines) or lines[end].strip() != fence[1]:
            return
    else:
        end = start + 1
        if end < len(lines) and (_ALTERNATIVE.match(lines[end].lstrip()) or _read_value(lines[end])):
            return
    basis = "\n".join(lines[index : end + int(bool(fence))]).strip()
    values = [re.sub(r"^\s*#\s?", "", row).strip() for row in lines[start:end] if row.strip()]
    if not values or len(basis) > _LIMIT:
        return
    if not fence and re.fullmatch(r"[+-]?\d+\.", values[0]):
        values[0] = values[0][:-1]
    if isinstance(call, ast.Compare) and len(values) == 1:
        equality = _TICK.match(values[0])
        if (
            equality
            and _same(_expression(equality[1]), call, bound)
            and re.match(r"(?i)^\s*(?:$|[.;]|whenever\b)", values[0][equality.end() :])
        ):
            return [_expected(True)], basis, True
    item = _read_value("\n".join(values))
    if item:
        return [item], basis, False
    items = [_read_value(value) for value in values]
    if all(items):
        return items, basis, False
    # A sentence can follow a heading directly, as in "(), the same as ...".
    if not fence:
        token = _atom(values[0])
        if token and _complete(values[0][len(token) :]):
            item = _read_value(token)
            if item:
                return [item], basis, False


def _proposal(line, call):
    """Bind class-wide validation requests only to the stated input type."""
    if not isinstance(call, ast.Call) or len(call.args) != 1 or call.keywords:
        return None
    cue = re.search(r"(?i)\b(?:proposal|propose|should|must)\b", _masked(line))
    if not cue or _NEGATIVE.search(line[: cue.start()]):
        return None
    sentence = re.split(r"\.\s", line[cue.start() :], 1)[0]
    if re.search(r"(?i)\b(?:not|never|or raise|or return)\b", sentence):
        return None
    try:
        argument = _literal(call.args[0], {})
    except _SYNTAX_ERRORS:
        return None
    domains = {"bool": bool, "boolean": bool, "string": str, "float": float, "int": int, "integer": int}
    match = re.search(
        r"(?i:\breject\s+`?([a-z]+?)`?s?(?: explicitly)?\s+(?:with\s+|\())"
        r"`?([A-Z]\w*Error)\b`?\)?",
        sentence,
    )
    if match and type(argument) is domains.get(match[1].lower()):
        return {"status": "exception", "exception": match[2]}, sentence[: match.end()].rstrip()
    match = re.search(
        r"(?i:\braise (?:a |an |single |clear ){0,3})"
        r"`?([A-Z]\w*Error)`? for non-integer (?:indices|indexes|arguments|inputs)\b",
        sentence,
    )
    if (
        match
        and type(argument) in (float, str)
        and any(
            isinstance(ref, ast.Call) and _name(ref.func) == _name(call.func)
            for ref in _references(sentence)
        )
    ):
        return {"status": "exception", "exception": match[1]}, sentence[: match.end()].rstrip()


def _layout(lines):
    """Identify code and output regions while preserving report coordinates."""
    blocks = []
    fence = ""
    start = None
    for i, raw in enumerate(lines):
        marker = _FENCE.match(raw)
        if fence and raw.strip() == fence:
            fence, start = "", None
        elif not fence and marker:
            fence = marker[1]
            start = i
        blocks.append(start)
    return blocks


def _attach(values, group, index, line, call):
    if re.search(r"(?i)\bslices?\b", _masked(line)) and not (
        isinstance(call, ast.Subscript) and isinstance(call.slice, ast.Slice)
    ):
        return None
    if len(values) == len(group) and index in group:
        return values[group.index(index)]
    if len(values) != 1 or not _GROUP.search(_masked(line)):
        return None
    if re.search(r"(?i)\bboth\b", line) and len(group) != 2:
        return None
    return values[0]


def _neighborhood(lines, group, index):
    """Separate adjacent examples only when a result statement divides them."""
    previous = [i for i in group if i < index]
    following = [i for i in group if i > index]

    def divided(a, b):
        return any(
            _HEAD.fullmatch(lines[i]) or next(_inline(lines[i]), None)
            for i in range(a + 1, b)
            if len(lines[i]) <= 5000
        )

    start = index
    for i in reversed(previous):
        if divided(i, start):
            break
        start = i
    last = index
    for i in following:
        if divided(last, i):
            return [pos for pos in group if start <= pos <= last], i
        last = i
    return [pos for pos in group if pos >= start], len(lines)


def _find(text, call, index):
    # Exclude multiline literals, including apparent headings or calls inside them.
    lines = _MULTILINE.sub(lambda m: "\n" * m[0].count("\n"), text).split("\n")
    raw = lines[index]
    if not raw.strip() or raw.lstrip().startswith("> "):
        return
    blocks = _layout(lines)
    block = blocks[index]
    if (
        block == index
        or block is not None
        and _FENCE.match(lines[block])[2].lower() not in ("", "python", "py", "pycon")
    ):
        return
    # Limit association to a short local example, or its immediately following
    # explanation. An expected output block can follow an intervening traceback.
    left = block + 1 if block is not None else max(0, index - 20)
    right = index + 1
    while right < min(len(lines), index + 48) and blocks[right] == block:
        right += 1
    if block is None:
        while left < index and blocks[left] is not None:
            left += 1
        left = max((i + 1 for i in range(left, index) if _FENCE.match(lines[i])), default=left)
    statements = {i: _statement(lines[i]) for i in range(left, right)}
    stmt = statements[index]
    bound = _bindings(statements[i] for i in range(left, index))
    asserted = _assertion(stmt, call, bound)
    if asserted is not None:
        yield asserted, raw.strip()
        return
    display = _display(stmt)
    if display is not None:
        if not _same(display, call, bound):
            return
    elif stmt is not None or block is not None:
        return
    elif (mentions := _references(raw)) and not any(_same(ref, call, bound) for ref in mentions):
        return
    prompts = any(lines[i].lstrip().startswith(">>>") for i in statements)
    group = [
        i
        for i, s in statements.items()
        if i == index
        or (
            isinstance(s, ast.Expr)
            and _display(s) is not None
            and (not prompts or lines[i].lstrip().startswith(">>>"))
        )
    ]
    group, stop = _neighborhood(lines, group, index)
    if (
        len(group) > 1
        and index == group[-1]
        and not lines[index - 1].strip()
        and all(
            _source(lines[i]).encode()[statements[i].end_col_offset :].lstrip().startswith(b"#")
            for i in group[:-1]
        )
    ):
        # A final isolated call after annotated controls.
        group = [index]
    if index and display is not None and isinstance(stmt, ast.Expr):
        check = re.fullmatch(
            r"\s*with (?:pytest\.raises|self\.assertRaises)\(([A-Z]\w*)\):\s*", lines[index - 1]
        )
        if (
            check
            and len(group) == 1
            and len(raw) - len(raw.lstrip()) > len(check[0]) - len(check[0].lstrip())
        ):
            yield {"status": "exception", "exception": check[1]}, lines[index - 1] + "\n" + raw

    crossed_example = False
    for pos in range(index, min(stop, index + 48)):
        row = lines[pos]
        if not row.strip() or len(row) > 5000:
            continue
        marker = _FENCE.match(row)
        if marker:
            if blocks[pos] == pos:
                crossed_example |= marker[2].lower() in ("python", "py", "pycon") or (
                    not marker[2]
                    and any(
                        isinstance(parsed := _statement(lines[i]), ast.Expr)
                        and _display(parsed) is not None
                        for i in range(pos + 1, min(len(lines), pos + 24))
                        if blocks[i] == pos
                    )
                )
            continue
        if blocks[pos] is not None and blocks[pos] != block:
            continue
        if row.lstrip().startswith(("> ", "Traceback ", "File ", ">>> ")) and pos != index:
            continue
        if pos > index and _LOG.search(lines[pos - 1]):
            continue
        if pos + 1 < len(lines) and _ALTERNATIVE.match(lines[pos + 1].lstrip()):
            continue
        current = statements.get(pos)
        attached = pos == index
        if current is not None and not isinstance(current, ast.AnnAssign):
            if not attached:
                # Repeated examples of the same call can contradict each other.
                if not isinstance(current, ast.Expr) or not _same(_display(current), call, bound):
                    continue
                attached = True
            # The only text eligible on a line of Python is its actual trailing comment.
            row = _source(row).encode()[current.end_col_offset :].decode().strip()
            if not row.startswith("#"):
                continue
        elif blocks[pos] is not None and not row.lstrip().startswith("#"):
            continue
        if not crossed_example and _HEAD.fullmatch(row):
            block_value = _fenced_value(lines, pos, call, bound)
            if block_value:
                values, basis, explicit = block_value
                yield _attach(values, [index] if explicit else group, index, row, call), basis
            continue
        proposal = None if crossed_example else _proposal(row, call)
        if proposal:
            yield proposal
        for values, basis, offset in _inline(row):
            selected = [index] if attached else group
            # An explicit inline operation is stronger than adjacency. Ignore
            # unrelated named examples, even if their values would fit.
            refs = _references(basis) or _references(row[:offset])
            if crossed_example and not refs:
                continue
            subject = row[:offset].rsplit(". ", 1)[-1] + basis
            collective = _GROUP.search(_masked(subject))
            if refs:
                if not any(_same(ref, call, bound) for ref in (refs if collective else refs[-1:])):
                    continue
                selected = [index]
            item = _attach(values, selected, index, subject, call)
            if item and (
                collective or len(values) > 1 or basis.lower().startswith(("instead of", "rather than"))
            ):
                basis = subject.strip()
            yield item, basis


def _resolve(text, source, line):
    call = _expression(source)
    if not isinstance(call, (ast.Call, ast.Subscript, ast.Attribute, ast.Compare)):
        return _NONE
    result, quote = _NONE
    # Displayed text and Python values can look alike. An explicit projection
    # constrains the return type, but never licenses coercing a supplied value.
    projection = bool if isinstance(call, ast.Compare) else None
    if isinstance(call, ast.Call) and isinstance(call.func, ast.Name):
        projection = {"str": str, "list": list, "sorted": list, "len": int, "hash": int}.get(call.func.id)
    for item, basis in _find(text, call, line - 1):
        if not item or not 1 <= len(basis.strip()) <= len(basis) <= _LIMIT or basis not in text:
            continue
        validate_expected(item, optional=False)
        if projection and item["status"] == "ok" and type(item["value"]) is not projection:
            return _NONE
        if result and not matches(result, item):
            return _NONE
        if not result:
            result, quote = item, basis
    return result, quote


if __name__ == "__main__":
    import resource

    resource.setrlimit(resource.RLIMIT_CPU, (2, 2))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    if sys.platform.startswith("linux"):
        resource.setrlimit(resource.RLIMIT_AS, (256 << 20, 256 << 20))
    try:
        request = json.loads(sys.stdin.buffer.read(400001))
        answer = _resolve(*request)
    except _SYNTAX_ERRORS:
        answer = _NONE
    print(json.dumps(answer, allow_nan=False))

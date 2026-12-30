"""Incremental syntax reader for pasted Click declarations.

A report is rarely a Python file. Read a single logical statement at a time,
then join adjacent decorators and their signature. Never parse a function body
as part of its declaration, repair an expression or execute report code.
"""

from __future__ import annotations

import ast
from collections import Counter
from dataclasses import dataclass, field
import io
import re
import tokenize

from . import click_fixture, click_schema
from .click_syntax import Snippet, literal, name, parse, require


@dataclass(frozen=True)
class Statement:
    start: int
    end: int
    proof: str
    node: ast.AST


@dataclass
class Header:
    start: int
    end: int
    proof: list[str]
    command: dict
    symbol: str | None
    parent: str | None
    automatic: bool
    bare: bool
    keys: tuple[str, ...] | None
    decorated: bool = False
    paths: set[int] = field(default_factory=set)
    translations: set[int] = field(default_factory=set)
    markers: dict[int, str] = field(default_factory=dict)


@dataclass
class Document:
    headers: list[Header] = field(default_factory=list)
    calls: list[Statement] = field(default_factory=list)
    rejected: list[int] = field(default_factory=list)


# Strip only explicit Markdown or interactive-Python gutters. A line with
# an ordinary shell prompt remains a transcript, never a Python statement.
_GUTTER = re.compile(r"^(?:[ \t]*>[ \t])?(?:[ \t]*(?:In \[\d{1,6}\]:|\.\.\.:|>>>|\.\.\.)[ \t])?")
_INLINE = re.compile(r"(?<!\x60)\x60(@?[a-zA-Z][^\n\r\x60]{2,380})\x60(?!\x60)")
_CALL = re.compile(r"[A-Za-z]\w{0,62}(?:\.[A-Za-z]\w{0,62}){0,2}\s*\(")
_ASSIGN = re.compile(r"(?:(?:class|def) +([A-Za-z]\w{0,62})\b|([A-Za-z]\w{0,62})(?:\.\w+)?[ \t]*=(?!=))")
_VALID_TYPES = {"int", "str", "bool", "float"}


def _expression(lines, at, *, header=False):
    """Read through one logical newline, or the signature's outer colon."""
    joined = "".join(lines[at : at + 24]).lstrip(" \t")[:2049]
    require(len(joined.split("\n", 1)[0]) <= 720)
    if joined.startswith("@"):
        joined = joined[1:]
    depth = 0
    try:
        for token in tokenize.generate_tokens(io.StringIO(joined).readline):
            if token.type == tokenize.OP:
                if token.string in ("(", "[", "{"):
                    depth += 1
                elif token.string in (")", "]", "}"):
                    depth -= 1
                require(0 <= depth <= 15)
            if header and token.string == ":" and not depth:
                count, end = token.end
                split = joined.splitlines(keepends=True)
                fragment = "".join(split[: count - 1]) + split[count - 1][:end] + " pass"
                break
            if token.type == tokenize.NEWLINE:
                require(not header)
                count = token.start[0]
                fragment = "".join(joined.splitlines(keepends=True)[:count])
                break
        else:
            raise ValueError("No complete declaration.")
    except (tokenize.TokenError, IndentationError, SyntaxError) as exc:
        raise ValueError("Incomplete declaration.") from exc
    require(len(fragment) < 2048)
    parsed = parse(fragment)
    require(parsed is not None and len(parsed.tree.body) == 1)
    statement = parsed.tree.body[0]
    if header:
        require(isinstance(statement, ast.FunctionDef))
        return statement, count
    if isinstance(statement, ast.Assign):
        require(
            len(statement.targets) == 1
            and isinstance(statement.targets[0], ast.Name)
            and isinstance(statement.value, ast.Call)
        )
        return statement, count
    require(isinstance(statement, ast.Expr))
    return statement.value, count


def _imports(lines):
    """Map only explicit Click imports. Ambiguous or rebound names abstain."""
    reader = Snippet("", ast.Module(body=[], type_ignores=[]))
    blocked = set()
    proofs = {}
    for line in lines:
        line = line.lstrip(" \t")
        binding = _ASSIGN.match(line)
        if binding:
            blocked.add(binding[1] or binding[2])
        if not line.startswith(("import ", "from ")) or len(line) > 240:
            continue
        entry = parse(line)
        if entry is None or len(entry.tree.body) != 1:
            continue
        node = entry.tree.body[0]
        if not isinstance(node, (ast.Import, ast.ImportFrom)):
            continue
        for alias in node.names:
            key = alias.asname or alias.name
            if isinstance(node, ast.Import) and alias.name == "click":
                reader.click_aliases.add(key)
                if key != "click":
                    proofs[key] = line.strip()
            elif (isinstance(node, ast.Import) and key == "typing" and alias.name == "typing") or (
                isinstance(node, ast.ImportFrom)
                and not node.level
                and node.module == "typing"
                and alias.name == key == "Optional"
            ):
                proofs[key] = line.strip()
            elif (
                isinstance(node, ast.ImportFrom)
                and not node.level
                and node.module in ("click", "click.decorators", "click.types")
            ):
                if key in reader.imports and reader.imports[key] != alias.name:
                    blocked.add(key)
                reader.imports[key] = alias.name
                proofs[key] = line.strip()
            else:
                blocked.add(key)
    require(not blocked.intersection(reader.click_aliases | reader.imports.keys()))
    require(not reader.click_aliases.intersection(reader.imports))
    reader.proofs = proofs
    reader.blocked = blocked
    return reader


def _call(expr):
    return expr.func if isinstance(expr, ast.Call) else expr


def _path(reader, value):
    # Only the fact that an ordinary declaration was path-like survives.
    # No Path or File object is constructed and no name is resolved.
    if not isinstance(value, ast.Call) or len(value.args) > 1:
        return False
    kind = reader.click_name(value.func)
    if kind not in ("Path", "File"):
        return False
    path = kind == "Path"
    if value.args:
        arg = value.args[0]
        if not isinstance(arg, ast.Constant):
            return False
        if path and type(arg.value) is not bool or not path and arg.value not in ("r", "rb", "w", "wb"):
            return False
    allowed = (
        {"exists", "file_okay", "dir_okay", "writable", "readable", "resolve_path"} if path else {"lazy"}
    )
    if path and value.args:
        allowed.remove("exists")
    return len(value.keywords) == len({kw.arg for kw in value.keywords}) and all(
        kw.arg in allowed and isinstance(kw.value, ast.Constant) and type(kw.value.value) is bool
        for kw in value.keywords
    )


def _parameter(reader, header, node, constructor=False):
    require(isinstance(node, ast.Call))
    index = len(header.command["params"])
    require(len(node.keywords) == len({k.arg for k in node.keywords}) and index < 10)
    kept = []
    for kw in node.keywords:
        value = kw.value
        if kw.arg == "type":
            require(not any(isinstance(n, ast.Name) and n.id in reader.blocked for n in ast.walk(value)))
        if kw.arg == "type" and _path(reader, value):
            header.paths.add(index)
            continue
        if (
            kw.arg == "type"
            and isinstance(value, ast.Subscript)
            and name(value.value) in ("Optional", "typing.Optional")
        ):
            require(name(value.slice) in _VALID_TYPES and index not in header.markers)
            header.markers[index] = "optional_" + name(value.slice)
            continue
        if kw.arg == "default" and isinstance(value, ast.Lambda):
            args = value.args
            require(not (args.args or args.posonlyargs or args.kwonlyargs or args.vararg or args.kwarg))
            require(index not in header.markers)
            header.markers[index] = "lambda"
            continue
        if (
            kw.arg == "help"
            and isinstance(value, ast.Call)
            and name(value.func) in ("_", "gettext", "gettext.gettext")
        ):
            require(len(value.args) == 1 and not value.keywords and type(literal(value.args[0])) is str)
            kw = ast.keyword(arg="help", value=value.args[0])
            header.translations.add(index)
        require(kw.arg not in (None, "callback", "cls", "shell_complete", "autocompletion"))
        kept.append(kw)
    copy = ast.Call(func=node.func, args=node.args, keywords=kept)
    param = reader.parameter(copy, constructor=constructor)
    try:
        click_schema._parameter(param)
    except ValueError:
        # Only the existing construction-only grammar may observe bad
        # declarations. Never send such an option through a parser.
        require(index not in header.markers and index not in header.paths)
        click_fixture.validate(
            {"action": "contract", "operation": "declaration", "param": param, "path": False}
        )
        header.markers[index] = "invalid"
    header.command["params"].append(param)


def _collect(reader, declarations, fn, *, constructor=False):
    symbol = fn.node.name if fn else None
    signatures = None
    if fn:
        args = fn.node.args
        if not (args.kwarg or args.vararg or args.posonlyargs):
            signatures = tuple(a.arg for a in (*args.args, *args.kwonlyargs))
    command = {"name": symbol.lower().replace("_", "-") if symbol else "example", "params": [], "attrs": {}}
    used = {n.id for d in declarations for n in ast.walk(d.node) if isinstance(n, ast.Name)}
    proof = [line for k, line in reader.proofs.items() if k in used] + [d.proof for d in declarations]
    if fn:
        proof.append(fn.proof)
    header = Header(
        declarations[0].start,
        (fn or declarations[-1]).end,
        proof,
        command,
        symbol,
        None,
        False,
        False,
        signatures,
    )
    root = None
    parameters = []
    for i, decl in enumerate(declarations):
        node = decl.node
        target = _call(node)
        key = reader.click_name(target)
        if key in ("option", "argument") or constructor and key in ("Option", "Argument"):
            parameters.append((i, node))
            continue
        if key in ("pass_context", "pass_obj") and not isinstance(node, ast.Call):
            if header.keys:
                header.keys = header.keys[1:]
            continue
        if not key and isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name):
            header.parent = target.value.id
            key = target.attr
        require(root is None and key in ("command", "group"))
        header.decorated = True
        root = i
        header.bare = not isinstance(node, ast.Call)
        attrs = {}
        if not header.bare:
            require(len(node.args) <= 1)
            if node.args:
                attrs["name"] = literal(node.args[0])
            for kw in node.keywords:
                require(kw.arg and kw.arg not in attrs)
                attrs[kw.arg] = reader.argument(kw.value, [])
        header.automatic = "name" not in attrs
        command["name"] = attrs.pop("name", command["name"])
        command["attrs"] = attrs
        if key == "group":
            command["commands"] = []
    if root is not None:
        parameters.sort(key=lambda pair: (pair[0] < root, abs(pair[0] - root)))
    for _, node in parameters:
        _parameter(reader, header, node, constructor)
    require(parameters or root is not None and symbol)
    valid = [p for i, p in enumerate(command["params"]) if header.markers.get(i) != "invalid"]
    click_schema.validate({"action": "help", "command": {**command, "params": valid}})
    return header


def _line_starts(raw):
    at = 0
    for line in raw:
        yield at
        at += len(line)


def read(text):
    raw = text.splitlines(keepends=True)
    if len(raw) > 1200 or any(len(row) > 4096 for row in raw):
        raise ValueError("Click document exceeds syntax bounds.")
    lines = [_GUTTER.sub("", line, count=1) for line in raw]
    offsets = list(_line_starts(raw))
    reader = _imports(lines)
    out = Document()

    def statement(i, *, header=False):
        # A greater-than sign *within* an ordinary multiline string
        # is text, even though it can start a Markdown blockquote.
        source = raw if lines[i] == raw[i] else lines
        node, count = _expression(source, i, header=header)
        proof = "".join(raw[i : i + count]).strip()
        return Statement(
            offsets[i], offsets[i] + sum(len(row) for row in raw[i : i + count]), proof, node
        ), i + count

    i = attempts = 0
    while i < len(lines) and attempts < 90 and len(out.headers) < 24:
        line = lines[i].lstrip(" \t")
        if line.startswith("@"):
            stack = []
            start = offsets[i]
            try:
                while i < len(lines) and lines[i].lstrip(" \t").startswith("@"):
                    attempts += 1
                    require(len(stack) < 14)
                    decl, i = statement(i)
                    stack.append(decl)
                    while i < len(lines) and (
                        not lines[i].strip() or lines[i].lstrip(" \t").startswith("#")
                    ):
                        i += 1
                fn = None
                if i < len(lines) and lines[i].lstrip(" \t").startswith("def "):
                    fn, i = statement(i, header=True)
                out.headers.append(_collect(reader, stack, fn))
            except ValueError:
                out.rejected.append(start)
                # Reject the whole unsupported stack; never cherry-pick the
                # last decorator from a stack that did not parse.
                while i < len(lines) and lines[i].lstrip(" \t").startswith("@"):
                    i += 1
            continue
        if _CALL.match(line) or _ASSIGN.match(line) and "(" in line:
            attempts += 1
            try:
                part, nxt = statement(i)
                if isinstance(part.node, ast.Assign):
                    expression = part.node.value
                    if reader.click_name(expression.func) in ("Option", "Argument"):
                        entry = Statement(part.start, part.end, part.proof, expression)
                        out.headers.append(_collect(reader, [entry], None, constructor=True))
                        i = nxt
                        continue
                if isinstance(part.node, ast.Call):
                    if reader.click_name(part.node.func) in ("Option", "Argument"):
                        out.headers.append(_collect(reader, [part], None, constructor=True))
                    else:
                        out.calls.append(part)
                    i = nxt
                    continue
            except ValueError:
                pass
        i += 1
    if i < len(lines):
        raise ValueError("Incomplete Click document.")
    for m in list(_INLINE.finditer(text))[:48]:
        body = m[1].lstrip("@")
        if not _CALL.match(body):
            continue
        try:
            node, count = _expression([body], 0)
            require(count == 1 and isinstance(node, ast.Call))
            part = Statement(m.start(), m.end(), m[1], node)
            key = reader.click_name(node.func)
            if key in ("Option", "Argument", "option", "argument"):
                out.headers.append(_collect(reader, [part], None, constructor=key[0].isupper()))
            elif name(node.func).endswith(".main"):
                out.calls.append(part)
        except ValueError:
            continue
    # A duplicated command name in unrelated fragments is not an entry
    # point. Such declarations can still support isolated metadata checks.
    counts = Counter(h.symbol for h in out.headers if h.symbol)
    out.calls = [c for c in out.calls if counts[name(c.node.func).split(".")[0]] <= 1]
    out.headers.sort(key=lambda h: h.start)
    # A standalone app.command declaration needs a Click-specific
    # anchor when its parent definition is omitted.
    owners = {h.symbol for h in out.headers if "commands" in h.command}
    out.headers = [h for h in out.headers if not h.parent or h.parent in owners or h.command["params"]]
    return out

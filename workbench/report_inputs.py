"""Recover ordinary Python expressions with their original report positions.

Used only by the disposable evidence worker. This is syntax recognition, never
evaluation. The host still has to compile every call against the indexed project.
"""

from __future__ import annotations

import ast
import collections
from dataclasses import dataclass
import io
import re
import textwrap
import tokenize

from . import expressions
from .report_examples import Example, _scope, path

_PROMPT = re.compile(r"^\s*(?:>>> |In(?: \[\d+\])?: |\.\.\. ?)(.*)$")
_BULLET = re.compile(r"^\s*(?:[-+*]|\d+\.) +(?=[\w.]+\()")
_CODE_WORDS = re.compile(r"^(?:from |import |for |assert |[a-zA-Z_]\w*\s*=|[a-zA-Z_][\w.]*\s*\()")
_START = re.compile(r"(?<![\w.])(?:[A-Za-z]\w*\.){0,6}[A-Za-z]\w*\(")
_SAFE_PROMPT = re.compile(r"^\s*(?:>>> |In(?: \[\d+\])?: )")
_FORMATTERS = {
    "print",
    "repr",
    "ascii",
    "list",
    "tuple",
    "dict",
    "bool",
    "len",
    "type",
    "sorted",
    "str",
    "int",
    "sum",
    "all",
    "any",
}


@dataclass(frozen=True)
class Input:
    value: ast.expr
    item: Example
    presentation: str
    inline: bool = False

    @property
    def call(self):
        return ast.unparse(self.value)


def _inline(line):
    """Take a whole inline call, including a method or index after the closing paren."""
    if len(line) > 2200 or line.lstrip().startswith(("#", ">", "```", "~~~")):
        return
    line = re.sub(r"^\s*[-+*]\s+(?=`)", "", line)
    start = 0
    for _ in range(10):
        found = _START.search(line, start)
        if not found:
            return
        pos = found.start()
        start = found.end()
        if line[:pos].rstrip().endswith(("'", '"', "def", "class")):
            continue
        level = 0
        end = None
        try:
            tokens = tokenize.generate_tokens(io.StringIO(line[pos:]).readline)
            for tok in tokens:
                if tok.type != tokenize.OP:
                    continue
                if tok.string in {"(", "[", "{"}:
                    level += 1
                elif tok.string in {")", "]", "}"}:
                    level -= 1
                    if level == 0:
                        end = pos + tok.end[1]
                        if not re.match(r"(?:\[|\.\w+\()", line[end:]):
                            break
        except (SyntaxError, tokenize.TokenError):
            continue
        if end is None or level:
            continue
        start = end
        lead = line[:pos].strip(" \t`")
        suffix = line[end:].lstrip(" \t`")
        if re.search(r"(?:[([{=+\-*/%&|!~^@<>]|\b(?:and|or|not|is|in))$", lead) or re.match(
            r"(?:\.\w|[\[)=+\-*/%&|!~^@<>]|\b(?:and|or|is|in)\b)", suffix
        ):
            continue
        # A code span must contain the complete expression, never just the
        # inner function of an unsupported arithmetic or boolean operation.
        if line[:pos].count("`") % 2 and (
            line[:pos].rsplit("`", 1)[-1].strip()
            or "`" not in line[end:]
            or line[end:].split("`", 1)[0].strip()
        ):
            continue
        try:
            expr = ast.parse(line[pos:end], mode="eval").body
        except (SyntaxError, ValueError):
            continue
        if isinstance(expr, (ast.Call, ast.Subscript)):
            yield expr


def _groups(lines, doc):
    """Recover one scope across adjacent code lines even in unfenced prose."""
    fenced = {a: b for a, b, _ in doc.blocks}
    i = 1
    while i <= len(lines):
        if i in fenced:
            end = fenced[i]
            if end <= len(lines):
                yield i + 1, end - 1, True
            i = end + 1
            continue
        text = lines[i - 1].strip()
        if not text:
            i += 1
            continue
        if not (_CODE_WORDS.match(text) or _SAFE_PROMPT.match(text) or _BULLET.match(text)):
            if "(" in text:
                yield i, i, False
            i += 1
            continue
        start = i
        i += 1
        while i <= len(lines) and i not in fenced:
            line = lines[i - 1]
            if line.strip() and not (
                _CODE_WORDS.match(line.strip())
                or _PROMPT.match(line)
                or line.startswith((" ", "\t"))
                or line.lstrip().startswith((")", "]", "}", "# "))
            ):
                break
            i += 1
        yield start, i - 1, True


def _chunks(typed, doc):
    lines = typed.split("\n")
    for start, end, block in _groups(lines, doc):
        if end < start:
            continue
        group = []
        for n in range(start, end + 1):
            line = lines[n - 1]
            if m := _PROMPT.match(line):
                line = m[1]
            else:
                line = _BULLET.sub("", line)
            group.append((n, line))
        if block:
            try:
                yield (
                    ast.parse(textwrap.dedent("\n".join(row for _, row in group))),
                    start - 1,
                    start,
                    end,
                    False,
                )
                continue
            except (SyntaxError, ValueError):
                pass
        # Do not turn broken multiline setup into a detached call. A prose
        # example must itself be a complete expression with closed delimiters.
        if start in doc.fenced:
            continue
        for n, line in group:
            for expr in _inline(line):
                yield (
                    ast.Module(
                        body=[
                            ast.Expr(
                                value=expr,
                                lineno=1,
                                col_offset=0,
                                end_lineno=expr.end_lineno,
                                end_col_offset=expr.end_col_offset,
                            )
                        ],
                        type_ignores=[],
                    ),
                    n - 1,
                    n,
                    n,
                    True,
                )


class _Containers(ast.NodeTransformer):
    """Lower a small, unshadowed constructor to data, preserving order and types."""

    def visit_Call(self, node):
        node = self.generic_visit(node)
        func = path(node.func)
        if func == "dict" and not node.args and all(k.arg for k in node.keywords):
            keys = [k.arg for k in node.keywords]
            if len(set(keys)) != len(keys):
                raise ValueError
            value = ast.Dict(
                keys=[ast.Constant(value=k) for k in keys], values=[k.value for k in node.keywords]
            )
        elif (
            func in ("list", "tuple")
            and not node.keywords
            and (not node.args or len(node.args) == 1 and isinstance(node.args[0], (ast.Tuple, ast.List)))
        ):
            kind = ast.Tuple if func == "tuple" else ast.List
            value = kind(elts=node.args[0].elts if node.args else [], ctx=ast.Load())
        else:
            return node
        expressions._literal(value, {})
        return ast.copy_location(value, node)


def _shadowed(tree):
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store) and node.id in _FORMATTERS:
            return True
        if isinstance(node, ast.alias) and (
            (node.asname or node.name.split(".")[0]) in _FORMATTERS or node.name == "*"
        ):
            return True
    return False


def _pure(expr, depth=0):
    if depth > 8:
        return False
    if isinstance(expr, ast.Subscript):
        if not _pure(expr.value, depth + 1):
            return False
        if isinstance(expr.slice, ast.Slice):
            return all(
                v is None or isinstance(v, ast.Constant) and type(v.value) is int
                for v in (expr.slice.lower, expr.slice.upper, expr.slice.step)
            )
        return isinstance(expr.slice, ast.Constant) and type(expr.slice.value) in (int, str)
    if not isinstance(expr, ast.Call):
        return False
    if isinstance(expr.func, ast.Attribute) and not path(expr.func):
        if expr.func.attr.startswith("_") or not _pure(expr.func.value, depth + 1):
            return False
    elif not path(expr.func) or any(n.startswith("_") for n in path(expr.func).split(".")):
        return False
    if any(not k.arg for k in expr.keywords):
        return False
    for arg in [*expr.args, *(k.value for k in expr.keywords)]:
        if isinstance(arg, (ast.Call, ast.Subscript)):
            if not _pure(arg, depth + 1):
                return False
        else:
            try:
                literal = expressions._literal(arg, {})
            except ValueError:
                return False
            if not expressions._size_ok(literal):
                return False
    return True


class Occurrences(list):
    """Unresolved printed output can belong to something outside our grammar."""

    def __init__(self):
        super().__init__()
        self.unresolved = set()


def collect(typed, doc):
    budget = [240]
    ids = set()
    occurrences = Occurrences()
    inputs = []
    for tree, offset, start, end, inline in _chunks(typed, doc):
        if _shadowed(tree):
            continue
        try:
            tree = _Containers().visit(tree)
        except ValueError:
            continue
        loops = {node.end_lineno + offset: node for node in tree.body if isinstance(node, ast.For)}
        # Keep track of output even when the existing syntax reader has
        # intentionally ignored it (multiple arguments, constants, etc.).
        prints = collections.Counter(
            offset + node.lineno
            for node in ast.walk(tree)
            if isinstance(node, ast.Call) and path(node.func) == "print"
        )
        group = list(_scope(tree.body, offset, start, end, {}, budget))
        for example in group:
            if example.printed and any(isinstance(node, ast.Call) for node in ast.walk(example.expr)):
                prints[example.line] -= 1
        occurrences.unresolved.update(n for n, k in prints.items() if k > 0)
        for example in group:
            occurrences.append(example)
            expr = example.expr
            if example.position is not None:
                loop = loops.get(example.last)
                if (
                    not loop
                    or not example.printed
                    or example.assigned
                    or sum(isinstance(n, ast.Call) and path(n.func) == "print" for n in ast.walk(loop))
                    != 1
                ):
                    continue
            presentation = "print" if example.printed else "return"
            if (
                isinstance(expr, ast.Call)
                and path(expr.func) in {"ascii", "repr"}
                and len(expr.args) == 1
                and not expr.keywords
            ):
                presentation = path(expr.func)
                expr = expr.args[0]
            if not _pure(expr):
                continue
            item = Input(expr, example, presentation, inline)
            key = (item.call, example.line, example.position)
            if key in ids or len(item.call) > 6000:
                continue
            ids.add(key)
            inputs.append(item)
            if len(inputs) >= 32:
                return inputs, occurrences
    return inputs, occurrences

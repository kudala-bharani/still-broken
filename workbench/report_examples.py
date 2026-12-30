"""A bounded, syntax-only view of examples inside one issue.

Used by the isolated report_links worker. All positions are one-based, including
the title. No project files, docs, history or execution results are available.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass
import re

from . import expressions


def path(node):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute) and (base := path(node.value)):
        return f"{base}.{node.attr}"
    return ""


def _same(left, right, names, depth=0):
    """Compare concrete syntax with aliases only at a bound call site."""
    if depth > 28:
        return False
    if isinstance(left, ast.Call) and isinstance(right, ast.Call):
        left_path, right_path = path(left.func), path(right.func)
        if left_path and right_path in names:
            valid = left_path in names or (
                "." not in left_path and left_path in {p.split(".")[-1] for p in names}
            )
        else:
            valid = _same(left.func, right.func, names, depth + 1)
        return (
            valid
            and _same(left.args, right.args, names, depth + 1)
            and _same(left.keywords, right.keywords, names, depth + 1)
        )
    if type(left) is not type(right):
        return False
    if isinstance(left, ast.AST):
        return all(
            _same(getattr(left, k), getattr(right, k), names, depth + 1)
            for k in left._fields
            if k != "kind"
        )
    if isinstance(left, list):
        return len(left) == len(right) and all(_same(a, b, names, depth + 1) for a, b in zip(left, right))
    # Distinguish negative zero and Boolean vs integer literals.
    return repr(left) == repr(right)


class _Expand(ast.NodeTransformer):
    """Substitute only earlier values from a single parseable block."""

    def __init__(self, env):
        self.env = env
        self.fuel = 1600

    def visit(self, node):
        self.fuel -= 1
        if self.fuel < 0:
            raise ValueError
        # Shallow copies prevent a first iteration mutating later syntax.
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and node.id in self.env:
            value = self.env[node.id]
            if value is None:
                raise ValueError
            for _ in ast.walk(value):
                self.fuel -= 1
                if self.fuel < 0:
                    raise ValueError
            return value
        clone = type(node)(**{k: list(v) if isinstance(v, list) else v for k, v in ast.iter_fields(node)})
        return super().visit(ast.copy_location(clone, node))

    def visit_BinOp(self, node):
        node = self.generic_visit(node)
        if not isinstance(node.op, ast.Mult):
            return node
        left, right = node.left, node.right
        if isinstance(left, ast.Constant):
            left, right = right, left
        if (
            isinstance(left, (ast.List, ast.Tuple))
            and isinstance(right, ast.Constant)
            and type(right.value) is int
            and 1 <= right.value <= 32
            and 0 < len(left.elts) * right.value <= 128
            and all(isinstance(child, ast.Constant) for child in left.elts)
        ):
            left = type(left)(elts=left.elts * right.value, ctx=ast.Load())
            return ast.copy_location(left, node)
        return node


@dataclass(frozen=True)
class Example:
    expr: ast.expr
    line: int
    end: int
    start: int
    stop: int
    printed: bool
    position: int | None = None
    count: int = 1
    last: int = 0
    assigned: str = ""


def _scope(body, offset, start, stop, env, budget, loop=None):
    for stmt in body:
        budget[0] -= 1
        if budget[0] < 0:
            raise ValueError
        line = stmt.lineno + offset
        end = stmt.end_lineno + offset
        if isinstance(stmt, (ast.Import, ast.ImportFrom)):
            for item in stmt.names:
                if isinstance(stmt, ast.ImportFrom):
                    key = item.asname or item.name
                    ref = f"{stmt.module}.{item.name}" if stmt.module and not stmt.level else ""
                else:
                    key = item.asname or item.name.split(".")[0]
                    ref = item.name if item.asname else key
                if ref and all(k.isidentifier() for k in ref.split(".")):
                    env[key] = ast.parse(ref, mode="eval").body
            continue
        if (
            isinstance(stmt, ast.For)
            and not stmt.orelse
            and loop is None
            and isinstance(stmt.target, ast.Name)
            and all(isinstance(child, (ast.Assign, ast.Expr)) for child in stmt.body)
        ):
            seq = _Expand(env).visit(stmt.iter)
            if isinstance(seq, (ast.Tuple, ast.List)) and 0 < len(seq.elts) <= 32:
                for index, item in enumerate(seq.elts):
                    nested = dict(env)
                    nested[stmt.target.id] = item
                    yield from _scope(
                        stmt.body, offset, start, stop, nested, budget, (index, len(seq.elts), end)
                    )
            for node in ast.walk(stmt):
                if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
                    env[node.id] = None
            continue
        assigned = ""
        if (
            isinstance(stmt, ast.Assign)
            and len(stmt.targets) == 1
            and isinstance(stmt.targets[0], ast.Name)
        ):
            assigned = stmt.targets[0].id
        elif isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name) and stmt.value:
            assigned = stmt.target.id
        elif not isinstance(stmt, (ast.Expr, ast.Assert)):
            for node in ast.walk(stmt):
                if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
                    env[node.id] = None
            continue
        try:
            value = _Expand(env).visit(stmt.test if isinstance(stmt, ast.Assert) else stmt.value)
        except ValueError:
            if assigned:
                env[assigned] = None
            continue
        if assigned:
            env[assigned] = value
        if not any(isinstance(x, ast.Call) for x in ast.walk(value)):
            continue
        display = isinstance(value, ast.Call) and path(value.func) == "print" and not value.keywords
        if display and len(value.args) == 1:
            value = value.args[0]
        elif (
            display
            and len(value.args) == 2
            and isinstance(value.args[0], ast.Constant)
            and value.args[0].value in ("->", "=>", "→")
        ):
            value = value.args[1]
        elif display:
            continue
        yield Example(value, line, end, start, stop, display, *(loop or (None, 1, end)), assigned)


def examples(typed):
    budget = [300]
    for lines in expressions._parts(typed):
        if not lines:
            continue
        lines = [
            (n, re.sub(r"^\s*(?:[-*+]\s+|\d+[.)]\s+)(?=[A-Za-z_]\w*(?:\.\w+)*\()", "", line))
            for n, line in lines
        ]
        for tree, offset in expressions._chunks(lines):
            yield from _scope(tree.body, offset, lines[0][0], lines[-1][0], {}, budget)


class View:
    """Which data in the issue actually flows into this particular operation?"""

    def __init__(self, all_examples, call, names):
        self.wanted = ast.parse(call, mode="eval").body
        self.names = set(names)
        self.exact = []
        self.related = []
        self.other = []
        self.outlets = []
        self.comparisons = []
        self.foreign = []
        self.mixed = False
        keys = {key.split(".")[-1] for key in names}
        for item in all_examples:
            nodes = [node for node in ast.walk(item.expr) if isinstance(node, ast.Call)]
            relevant = [node for node in nodes if path(node.func).split(".")[-1] in keys]
            if not relevant:
                if any(
                    path(node.func) and not path(node.func).endswith(("Error", "Warning"))
                    for node in nodes
                ):
                    self.foreign.append(item)
                continue
            self.related.append(item)
            if self.matches(item.expr):
                self.exact.append(item)
            elif any(self.matches(node) for node in nodes):
                if isinstance(item.expr, ast.Compare) or (
                    isinstance(item.expr, ast.Call)
                    and path(item.expr.func).split(".")[-1].startswith("assert")
                ):
                    self.comparisons.append(item)
                else:
                    self.outlets.append(item)
            else:
                self.other.append(item)
            for node in relevant:
                if path(node.func) not in self.names and "." in path(node.func):
                    self.mixed = True

    def matches(self, expr):
        return _same(expr, self.wanted, self.names)

    @property
    def single(self):
        return bool(self.exact) and not self.other and not self.mixed and not self.outlets

    @property
    def first(self):
        if isinstance(self.wanted, ast.Call) and self.wanted.args:
            return self.wanted.args[0]
        return None

    def printed(self):
        return any(item.printed for item in self.exact)

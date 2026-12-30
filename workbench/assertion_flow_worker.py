"""Bounded syntax-only analysis of branches and method calls on shared receivers."""

from __future__ import annotations

import ast
from dataclasses import dataclass
import json
from pathlib import Path
import resource
import sys
import textwrap

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workbench import expressions
from workbench.state_guard_worker import _blocks, _callee, _DEFINITIONS


@dataclass(frozen=True, slots=True)
class _Value:
    origin: ast.AST | None = None
    method: str = ""
    branches: frozenset = frozenset()


_UNKNOWN = _Value()


def _join(left, right, line):
    if left == right:
        return left
    a, b = left.origin, right.origin
    if (
        not left.branches
        and not right.branches
        and isinstance(a, ast.Constant)
        and isinstance(b, ast.Constant)
        and left.method == right.method
        and type(a.value) is type(b.value)
        and a.value == b.value
    ):
        return left
    lines = {line, *(node.lineno for node in (a, b) if node is not None)}
    return _Value(branches=left.branches | right.branches | lines)


class _Findings:
    def __init__(self, sites):
        self.lines = {line: [] for line, _ in sites}
        self.branch = set()
        self.first = {}
        self.later = set()
        self.asserted = set()

    def cite(self, line, call, method=""):
        if line in self.lines and isinstance(call, ast.Call):
            self.lines[line].append((method or _callee(call), call))

    def flags(self, sites):
        for call, owner in self.first.items():
            # A fallback can cite the first call or even just the constructor.
            # Keep an independently asserted first observation intact.
            if call not in self.asserted:
                self.later.update((call, owner))
        result = []
        for line, symbol in sites:
            rows = self.lines[line]
            calls = {call for name, call in rows if name == symbol} or {call for _, call in rows}
            result.append("b" if calls & self.branch else "r" if calls & self.later else "0")
        return "".join(result)


class _Scope:
    def __init__(self, findings, parent=None):
        self.found = findings
        self.names = parent.names.copy() if parent else {}
        self.seen = parent.seen.copy() if parent else {}

    def _fork(self, node, stmt):
        # Calls in opposite arms cannot precede one another on the same path.
        if isinstance(node.test, ast.Constant) and type(node.test.value) is bool:
            arm = node.body if node.test.value else node.orelse
            if isinstance(node, ast.IfExp):
                return self.expr(arm, stmt)
            return self.read(arm)
        self.expr(node.test, stmt)
        children = []
        results = []
        for arm in (node.body, node.orelse):
            child = _Scope(self.found, self)
            children.append(child)
            if isinstance(node, ast.IfExp):
                results.append(child.expr(arm, stmt))
            else:
                child.read(arm)
        left, right = children
        for key in left.names.keys() | right.names.keys():
            self.names[key] = _join(
                left.names.get(key, _UNKNOWN), right.names.get(key, _UNKNOWN), node.lineno
            )
        self.seen = left.seen
        for key, calls in right.seen.items():
            self.seen[key] = self.seen.get(key, frozenset()) | calls
        if results:
            return _join(*results, node.lineno)

    def _call(self, node, stmt):
        fn = self.expr(node.func, stmt)
        inputs = [self.expr(arg, stmt) for arg in node.args]
        inputs.extend(self.expr(kw.value, stmt) for kw in node.keywords)
        method = fn.method.rpartition(".")[2] or _callee(node)
        self.found.cite(stmt.lineno, node, method)
        if node.lineno != stmt.lineno:
            self.found.cite(node.lineno, node, method)
        branches = fn.branches.union(*(arg.branches for arg in inputs))
        if branches:
            self.found.branch.add(node)
            for line in branches:
                self.found.cite(line, node, method)
        # Constructor syntax is unique even when two calls have identical text.
        # A simple name alias, or a saved bound method, retains that identity.
        if fn.method and isinstance(fn.origin, (ast.Call, ast.List, ast.Dict, ast.Set)):
            key = (fn.origin, fn.method)
            if key in self.seen:
                self.found.later.add(node)
                for earlier in self.seen[key]:
                    self.found.first[earlier] = fn.origin
            else:
                self.seen[key] = frozenset({node})
        if isinstance(stmt, ast.Assert):
            self.found.asserted.add(node)
        return _Value(node, branches=branches)

    def expr(self, node, stmt):
        if isinstance(node, ast.Name):
            value = self.names.get(node.id, _Value(node))
            if isinstance(stmt, ast.Assert) and isinstance(value.origin, ast.Call):
                self.found.cite(stmt.lineno, value.origin)
                self.found.asserted.add(value.origin)
            return value
        if isinstance(node, ast.Call):
            return self._call(node, stmt)
        if isinstance(node, ast.Attribute):
            value = self.expr(node.value, stmt)
            path = f"{value.method}.{node.attr}" if value.method else node.attr
            return _Value(value.origin, path, value.branches)
        if isinstance(node, ast.IfExp):
            return self._fork(node, stmt)
        if isinstance(node, ast.NamedExpr):
            value = self.expr(node.value, stmt)
            self._assign(node.target, value)
            return value
        if node is None or isinstance(node, (*_DEFINITIONS, ast.Lambda, ast.GeneratorExp)):
            return _UNKNOWN
        branches = frozenset().union(
            *(self.expr(child, stmt).branches for child in ast.iter_child_nodes(node))
        )
        return _Value(node, branches=branches)

    def _assign(self, target, value):
        if isinstance(target, ast.Name):
            self.names[target.id] = value
        elif isinstance(target, (ast.List, ast.Tuple)):
            for item in target.elts:
                self._assign(item, _Value(item, branches=value.branches))

    def read(self, body):
        for stmt in body:
            if isinstance(stmt, _DEFINITIONS):
                if any(stmt.lineno < n <= stmt.end_lineno for n in self.found.lines):
                    child = _Scope(self.found, self)
                    if not isinstance(stmt, ast.ClassDef):
                        for arg in ast.walk(stmt.args):
                            if isinstance(arg, ast.arg):
                                child.names.pop(arg.arg, None)
                    child.read(stmt.body)
                self.names.pop(stmt.name, None)
            elif isinstance(stmt, ast.If):
                self._fork(stmt, stmt)
            elif isinstance(stmt, (ast.With, ast.AsyncWith)):
                context = stmt.items[0].context_expr
                if (
                    len(stmt.items) == len(stmt.body) == 1
                    and isinstance(stmt.body[0], ast.Expr)
                    and isinstance(context, ast.Call)
                    and _callee(context) in ("raises", "assertRaises")
                ):
                    result = self.expr(stmt.body[0].value, stmt)
                    self.found.asserted.add(result.origin)
                else:
                    self.read(stmt.body)
            elif isinstance(stmt, (ast.Import, ast.ImportFrom)):
                for part in stmt.names:
                    self.names.pop(part.asname or part.name.partition(".")[0], None)
            elif isinstance(stmt, (ast.Assign, ast.AnnAssign, ast.AugAssign)) and stmt.value:
                if (
                    isinstance(stmt, ast.Assign)
                    and len(stmt.targets) == 1
                    and isinstance(stmt.targets[0], (ast.List, ast.Tuple))
                    and isinstance(stmt.value, (ast.List, ast.Tuple))
                    and len(stmt.targets[0].elts) == len(stmt.value.elts)
                ):
                    values = [self.expr(item, stmt) for item in stmt.value.elts]
                    for target, value in zip(stmt.targets[0].elts, values, strict=True):
                        self._assign(target, value)
                    continue
                value = self.expr(stmt.value, stmt)
                if isinstance(stmt, ast.AugAssign):
                    value = _Value(stmt, branches=value.branches)
                if isinstance(stmt.value, (ast.Name, ast.Attribute)):
                    self.found.cite(stmt.lineno, value.origin, value.method.rpartition(".")[2])
                for target in stmt.targets if isinstance(stmt, ast.Assign) else [stmt.target]:
                    self._assign(target, value)
            elif isinstance(stmt, ast.Delete):
                for target in stmt.targets:
                    self._assign(target, _Value(stmt))
            elif isinstance(stmt, ast.Assert):
                self.expr(stmt.test, stmt)
            elif isinstance(stmt, (ast.Expr, ast.Return)):
                self.expr(stmt.value, stmt)


def _chunks(lines, depth=0):
    """Keep indented branches together when surrounding prose is not Python."""
    if not lines:
        return
    if depth < 6 and len(lines) > 1 and any(raw.lstrip().startswith("if ") for _, raw in lines):
        try:
            tree = ast.parse(textwrap.dedent("\n".join(raw for _, raw in lines)))
        except SyntaxError as error:
            n = error.lineno
            if n and 1 <= n <= len(lines):
                yield from _chunks(lines[: n - 1], depth + 1)
                yield from expressions._chunks(lines[n - 1 : n])
                yield from _chunks(lines[n:], depth + 1)
                return
        else:
            yield tree, lines[0][0] - 1
            return
    yield from expressions._chunks(lines)


def check(fields, sites):
    if sum(map(len, fields)) > 32000 or len(sites) > 5:
        raise ValueError
    findings = _Findings(sites)
    for block in _blocks(fields):
        if not block or not any(block[0][0] <= n <= block[-1][0] for n in findings.lines):
            continue
        start = previous = block[0][0] - 1
        scope = _Scope(findings)
        for tree, offset in _chunks(block):
            gap = block[previous - start : offset - start]
            if any(s.strip() and not s.lstrip().startswith("#") for _, s in gap):
                scope = _Scope(findings)
            ast.increment_lineno(tree, offset)
            scope.read(tree.body)
            previous = tree.body[-1].end_lineno if tree.body else offset
    return findings.flags(sites)


if __name__ == "__main__":
    resource.setrlimit(resource.RLIMIT_CPU, (2, 2))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    if sys.platform.startswith("linux"):
        resource.setrlimit(resource.RLIMIT_AS, (256 << 20, 256 << 20))
    sys.stdout.write(check(*json.loads(sys.stdin.buffer.read(256001))))

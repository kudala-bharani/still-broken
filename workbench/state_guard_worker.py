"""Track changed inputs inside one example. Only this bounded process reads Python syntax."""

from __future__ import annotations

import ast
import json
from pathlib import Path
import resource
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workbench import bindings, expressions

_DEFINITIONS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
_READERS = {"len", "print", "repr", "str", "bool", "id", "type", "hash"}


def _walk(node, readers=()):
    yield node
    if isinstance(node, (*_DEFINITIONS, ast.Lambda, ast.GeneratorExp)):
        return
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in readers:
        return
    for child in ast.iter_child_nodes(node):
        yield from _walk(child, readers)


def _loads(node, readers=()):
    return {n.id for n in _walk(node, readers) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)}


def _mutable(value):
    if isinstance(value, ast.Tuple):
        return any(_mutable(item) for item in value.elts)
    return not isinstance(value, (ast.Name, ast.Constant, ast.UnaryOp))


def _callee(call):
    if isinstance(call.func, ast.Attribute):
        return call.func.attr
    return call.func.id if isinstance(call.func, ast.Name) else ""


def _arguments(call):
    return tuple(ast.dump(node) for node in (*call.args, *call.keywords))


def _inputs(value):
    """Read just literal positions, never the spelling of a callable or a keyword."""
    if isinstance(value, ast.Name):
        yield value.id
    elif isinstance(value, (ast.List, ast.Tuple, ast.Set, ast.Dict, ast.Starred, ast.UnaryOp)):
        for child in ast.iter_child_nodes(value):
            yield from _inputs(child)


class _Scope:
    """Each name carries the mutable assignments its value may still reference."""

    def __init__(self, lines, unsafe, risks):
        self.lines = lines
        self.unsafe = unsafe
        self.risks = risks
        self.sources = {}
        self.changed = set()
        self.aliases = {}
        self.missing = set()
        self.created = {}
        self.replaced = {}

    def _forget(self, name):
        self.aliases.pop(name, None)
        self.missing.discard(name)
        self.created.pop(name, None)
        self.replaced.pop(name, None)

    def _unknown(self, value):
        return any(name not in self.sources or name in self.missing for name in _inputs(value))

    def _setup(self, stmt, value, used):
        # A fallback may cite the constructor, the method or its result. Relate
        # each risk to the actual callee, so unrelated arguments cannot veto it.
        risks = {}
        if stmt.lineno in self.lines:
            for source in self._sources(used):
                risks.update(self.risks.get(source, {}))
        for call in _walk(value):
            if not isinstance(call, ast.Call):
                continue
            if any(self._unknown(arg) for arg in call.args) or any(
                self._unknown(kw.value) for kw in call.keywords
            ):
                target = _callee(call)
                risks[self.aliases.get(target, target)] = 2
            if not isinstance(call.func, ast.Attribute) or not isinstance(call.func.value, ast.Name):
                continue
            receiver = call.func.value.id
            current = self.created.get(receiver)
            for earlier in self.replaced.get(receiver, ()):
                if earlier is current:
                    continue
                # The prior construction is not the setup for this receiver.
                self.unsafe.add(earlier)
                old = _callee(earlier.value)
                target = self.aliases.get(old, old)
                if current is None or _callee(current.value) != old:
                    risks[target] = 1
                elif _arguments(earlier.value) != _arguments(current.value):
                    risks[target, _arguments(earlier.value)] = 1
        if risks:
            self.risks[stmt] = risks

    def _bind(self, stmt, assigned, value):
        origin = stmt if isinstance(value, ast.Call) else None
        replaced = set()
        if isinstance(value, ast.Name):
            origin = self.created.get(value.id)
            replaced = self.replaced.get(value.id, set())
        missing = self._unknown(value)
        for name in assigned:
            previous = self.created.get(name)
            history = self.replaced.get(name, set()) | replaced
            if previous is not None:
                history.add(previous)
            self._forget(name)
            if history:
                self.replaced[name] = history
            if origin is not None:
                self.created[name] = origin
            if missing:
                self.missing.add(name)

    def _sources(self, names):
        return {source for name in names for source in self.sources.get(name, ())}

    def _captures(self, fn):
        # Keep captures with the helper. Only a call or escape of that helper can
        # affect the enclosing scope. Its parameters and locals shadow outer names.
        local = {arg.arg for arg in ast.walk(fn.args) if isinstance(arg, ast.arg)}
        used = set()
        for body in [fn.body] if isinstance(fn, ast.Lambda) else fn.body:
            for node in _walk(body, _READERS - self.sources.keys()):
                if isinstance(node, ast.Name):
                    (used if isinstance(node.ctx, ast.Load) else local).add(node.id)
        return self._sources(used - local)

    def _effects(self, stmt):
        touched = set()
        readers = _READERS - self.sources.keys()
        for node in _walk(stmt):
            if isinstance(node, ast.Call):
                # Include the receiver, keyword arguments and objects nested in containers.
                touched.update(_loads(node, readers))
            elif isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value:
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                if any(isinstance(t, (ast.Attribute, ast.Subscript)) for t in targets):
                    touched.update(_loads(node.value, readers))
            elif isinstance(node, (ast.Attribute, ast.Subscript)) and isinstance(
                node.ctx, (ast.Store, ast.Del)
            ):
                touched.add(bindings._root(node))
            elif isinstance(node, (ast.AugAssign, ast.NamedExpr)):
                name = bindings._root(node.target)
                touched.add(name)
                self.changed.add(name)
            elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Del):
                self.changed.add(node.id)
        affected = self._sources(touched)
        if affected:
            self.changed.update(name for name, refs in self.sources.items() if refs & affected)

    def _nested(self, stmt):
        # Defining a helper does not run its body. Only descend to inspect a cited example.
        if any(stmt.lineno < n <= stmt.end_lineno for n in self.lines):
            child = _Scope(self.lines, self.unsafe, self.risks)
            child.sources = self.sources.copy()
            child.changed = self.changed.copy()
            child.aliases = self.aliases.copy()
            child.missing = self.missing.copy()
            child.created = self.created.copy()
            child.replaced = self.replaced.copy()
            if not isinstance(stmt, ast.ClassDef):
                for arg in ast.walk(stmt.args):
                    if isinstance(arg, ast.arg):
                        child._forget(arg.arg)
                        child.sources[arg.arg] = set()
                        child.changed.discard(arg.arg)
            child.read(stmt.body)
        self._forget(stmt.name)
        self.sources[stmt.name] = set() if isinstance(stmt, ast.ClassDef) else self._captures(stmt)
        self.changed.discard(stmt.name)

    def read(self, body):
        for stmt in body:
            if stmt.lineno in self.lines:
                self.lines[stmt.lineno].append(stmt)
            if isinstance(stmt, _DEFINITIONS):
                self._nested(stmt)
                continue
            if isinstance(stmt, (ast.Import, ast.ImportFrom)):
                for part in stmt.names:
                    key = part.asname or part.name.split(".")[0]
                    self._forget(key)
                    if part.asname:
                        self.aliases[key] = part.name.split(".")[-1]
                    self.sources[key] = set()
                    self.changed.discard(key)
                continue
            assigned = []
            if isinstance(stmt, ast.Assign):
                assigned = [target.id for target in stmt.targets if isinstance(target, ast.Name)]
            elif isinstance(stmt, ast.AnnAssign) and stmt.value and isinstance(stmt.target, ast.Name):
                assigned = [stmt.target.id]
            value = stmt.value if assigned else stmt.test if isinstance(stmt, ast.Assert) else stmt
            used = _loads(value)
            self._setup(stmt, value, used)
            stale = self.changed & used
            if stale:
                self.unsafe.add(stmt)
                if isinstance(stmt, ast.Assert) or (
                    isinstance(stmt, ast.With)
                    and len(stmt.body) == 1
                    and any(
                        isinstance(item.context_expr, ast.Call)
                        and isinstance(item.context_expr.func, ast.Attribute)
                        and item.context_expr.func.attr in ("raises", "assertRaises")
                        for item in stmt.items
                    )
                ):
                    # Some readers discard the final assertion and offer just its setup.
                    self.unsafe.update(self._sources(stale))

            if isinstance(stmt, (ast.With, ast.AsyncWith)):
                for item in stmt.items:
                    self._effects(item.context_expr)
                self.read(stmt.body)
                continue

            # A call can change its arguments *after* using them. Its own result still
            # describes that call, provided the inputs were fresh on entry.
            self._effects(stmt)
            if assigned:
                self._bind(stmt, assigned, value)
                refs = self._sources(_loads(value, _READERS - self.sources.keys()))
                if isinstance(value, ast.Lambda):
                    refs.update(self._captures(value))
                if _mutable(value):
                    refs.add(stmt)
                for name in assigned:
                    self.sources[name] = refs
                    if stale:
                        self.changed.add(name)
                    else:
                        self.changed.discard(name)


def _blocks(fields):
    offset = 0
    for text in fields:
        typed = bindings.blank(text, bindings.outputs(text))
        for block in expressions._parts(typed):
            yield [(n + offset, raw) for n, raw in block]
        offset += text.count("\n") + 2  # report_text separates title and body with a blank line.


def _cited(statements, name, targets):
    """Disambiguate separate calls on one line when the symbol is visible."""
    if name and len(statements) > 1:
        matches = [
            stmt
            for stmt in statements
            if any(
                isinstance(n, ast.Attribute)
                and n.attr == name
                or isinstance(n, ast.Name)
                and n.id == name
                for n in _walk(stmt)
            )
        ]
        if matches:
            return matches
        constructors = [
            stmt
            for stmt in statements
            if any(isinstance(n, ast.Call) and _callee(n) in targets for n in _walk(stmt))
        ]
        if constructors:
            return constructors
    return statements


def _flag(statements, name, call, unsafe, risks):
    targets = set()
    if call:
        try:
            tree = ast.parse(call, mode="eval")
        except (ValueError, SyntaxError, OverflowError, RecursionError):
            pass
        else:
            for node in ast.walk(tree):
                if isinstance(node, ast.Call):
                    targets.add(_callee(node))
                    targets.add((_callee(node), _arguments(node)))
    if not targets and name:
        targets.update(name.split("."))
    cited = _cited(statements, name.split(".")[-1], targets)
    if unsafe.intersection(cited):
        return "1"
    return str(
        max((risks.get(stmt, {}).get(target, 0) for stmt in cited for target in targets), default=0)
    )


def check(fields, sites):
    if sum(map(len, fields)) > 32000 or len(sites) > 5:
        raise ValueError
    lines = {line: [] for line, _, _ in sites}
    unsafe = set()
    risks = {}
    for block in _blocks(fields):
        if not block or not any(block[0][0] <= n <= block[-1][0] for n in lines):
            continue
        start = block[0][0] - 1
        previous = start
        scope = _Scope(lines, unsafe, risks)
        for tree, offset in expressions._chunks(block):
            # The fallback parser skips prose between individual Python snippets.
            gap = block[previous - start : offset - start]
            if any(s.strip() and not s.lstrip().startswith("#") for _, s in gap):
                scope = _Scope(lines, unsafe, risks)
            ast.increment_lineno(tree, offset)
            scope.read(tree.body)
            previous = tree.body[-1].end_lineno if tree.body else offset
    return "".join(_flag(lines[n], name, call, unsafe, risks) for n, name, call in sites)


if __name__ == "__main__":
    resource.setrlimit(resource.RLIMIT_CPU, (2, 2))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    if sys.platform.startswith("linux"):
        resource.setrlimit(resource.RLIMIT_AS, (256 << 20, 256 << 20))
    sys.stdout.write(check(*json.loads(sys.stdin.buffer.read(256001))))

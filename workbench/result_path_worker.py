"""Locate a concrete result and its immediate uses in one example.

Run under -IBS. No execution, import resolution or attribute lookup on user
objects. Only literal assignments, a single chain of calls and the following
read are eligible. The parent must independently check the recovered call.
"""

from __future__ import annotations

import ast
import json
from pathlib import Path
import resource
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workbench import notation


def _require(ok):
    if not ok:
        raise ValueError


def _target(statement):
    if isinstance(statement, ast.Assign) and len(statement.targets) == 1:
        node = statement.targets[0]
    elif isinstance(statement, ast.AnnAssign) and statement.value:
        node = statement.target
    else:
        raise ValueError
    _require(isinstance(node, ast.Name))
    return node.id


def _body(module):
    # A single test function is a common way to show the failing assertion.
    body = list(module.body)
    if body and isinstance(body[-1], ast.FunctionDef):
        fn = body.pop()
        _require(all(isinstance(s, (ast.Import, ast.ImportFrom)) for s in body))
        _require(
            fn.name.startswith("test")
            and not fn.decorator_list
            and not any(isinstance(n, ast.arg) for n in ast.walk(fn.args))
            and not getattr(fn, "type_params", [])
        )
        body.extend(fn.body)
    _require(2 <= len(body) <= 16)
    _require(all(s.end_lineno < t.lineno for s, t in zip(body, body[1:])))
    return body


def _reference(expr, root):
    fields = []
    while isinstance(expr, (ast.Attribute, ast.Subscript)) and len(fields) < 5:
        if isinstance(expr, ast.Attribute):
            _require(expr.attr.isascii() and not expr.attr.startswith("_"))
            fields.append("." + expr.attr)
        else:
            index = expr.slice
            _require(isinstance(index, ast.Constant))
            key = index.value
            _require((type(key) is int and 0 <= key < 256) or (type(key) is str and len(key) <= 80))
            fields.append(f"[{key!r}]")
        expr = expr.value
    _require(isinstance(expr, ast.Name) and expr.id == root)
    return "".join(reversed(fields))


def describe(text, at):
    module = ast.parse(text)
    body = _body(module)
    selected, read = body[-2:]
    _require(selected.lineno == at)
    var = _target(selected)
    _require(isinstance(selected.value, (ast.Call, ast.Attribute, ast.Subscript)))
    # All state used by this call must come from simple, unreassigned names.
    # Reject hidden mutation, setup calls on unrelated state and star imports.
    seen, calls = set(), set()
    for statement in body[:-1]:
        if isinstance(statement, (ast.Import, ast.ImportFrom)):
            names = [n.asname or n.name.split(".")[0] for n in statement.names]
            _require(not getattr(statement, "level", 0))
        else:
            names = [_target(statement)]
            _require(
                not any(
                    isinstance(n, (ast.NamedExpr, ast.Lambda, ast.IfExp, ast.comprehension))
                    for n in ast.walk(statement)
                )
            )
            if any(isinstance(n, ast.Call) for n in ast.walk(statement)):
                calls.add(names[0])
        _require(not (set(names) & seen) and len(set(names)) == len(names))
        _require(all(n.isascii() and n != "*" for n in names))
        seen.update(names)

    for name in calls - {var}:
        uses = [n for n in ast.walk(selected.value) if isinstance(n, ast.Name) and n.id == name]
        _require(
            len(uses) == 1
            and sum(
                isinstance(n, ast.Name) and n.id == name and isinstance(n.ctx, ast.Load)
                for n in ast.walk(module)
            )
            == 1
        )
    module.body = body[:-1]
    notation_block = notation.Block()
    rows = list(notation_block.rows(module, 0))
    _require(rows and rows[-1]["line"] == at and rows[-1]["assigned"])
    _require(all(row["assigned"] for row in rows) and len(calls) <= len(rows))
    base = rows[-1]["tree"]
    answer = None
    if isinstance(read, ast.Assert):
        test = read.test
        _require(
            not read.msg
            and isinstance(test, ast.Compare)
            and len(test.ops) == 1
            and isinstance(test.ops[0], (ast.Eq, ast.Is))
        )
        value = test.comparators[0]
        expected = notation.syntax._literal(value, {})
        _require(isinstance(test.ops[0], ast.Eq) or expected is None or type(expected) is bool)
        answer = {"status": "ok", "value": expected}
        paths = [_reference(test.left, var)]
    else:
        _require(isinstance(read, ast.Expr) and isinstance(read.value, ast.Call))
        printer = read.value
        _require(
            isinstance(printer.func, ast.Name)
            and printer.func.id == "print"
            and "print" not in seen
            and not printer.keywords
            and 1 <= len(printer.args) <= 4
        )
        paths = [_reference(arg, var) for arg in printer.args]
        _require(len(paths) == len(set(paths)))
    return dict(
        tree=base,
        end=selected.end_lineno,
        line=read.lineno,
        finish=read.end_lineno,
        paths=paths,
        expected=answer,
    )


def main():
    resource.setrlimit(resource.RLIMIT_CPU, (2, 2))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    if sys.platform.startswith("linux"):
        resource.setrlimit(resource.RLIMIT_AS, (256 << 20, 256 << 20))
    data = json.loads(sys.stdin.buffer.read(128001))
    try:
        _require(len(data["code"]) <= 16000)
        row = describe(data["code"], data["at"])
        _require(notation.syntax._size_ok(row))
        print(json.dumps(row, ensure_ascii=False, allow_nan=False))
    except (ValueError, SyntaxError, TypeError, KeyError, RecursionError, OverflowError):
        print("null")


if __name__ == "__main__":
    main()

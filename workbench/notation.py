"""Parse a deliberately small part of Python syntax in a bounded subprocess.

Produces data only. No application import, eval, compile or code generation.
The parent checks the data against the exact project and binds every argument.
"""

from __future__ import annotations

import ast
import json
from pathlib import Path
import resource
import sys

if __package__:
    from . import expressions as syntax
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import expressions as syntax

VIEWS = {"list", "tuple", "sorted", "len", "str", "bool", "sum", "any", "all", "hash", "next"}
COMPARE = {ast.Eq: "==", ast.NotEq: "!=", ast.Lt: "<", ast.LtE: "<=", ast.Gt: ">", ast.GtE: ">="}
LIMIT = 36


class Block:
    def __init__(self):
        self.imports = {}
        self.bindings = {}
        self.expressions = {}

    def unbind(self, name):
        self.imports[name] = None
        self.expressions.pop(name, None)
        self.bindings.pop(name, None)

    def literal(self, node):
        # Avoid unrestricted arithmetic. Bounded powers are common in reports about numerical limits.
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Pow):
            a, b = syntax._literal(node.left, {}), syntax._literal(node.right, {})
            if type(a) is int and type(b) is int and 0 <= a <= 10 and 0 <= b <= 64:
                return self.integer(a**b)
        if isinstance(node, ast.Constant) and type(node.value) is int:
            return self.integer(node.value)
        if (
            isinstance(node, ast.UnaryOp)
            and isinstance(node.op, (ast.USub, ast.UAdd))
            and isinstance(node.operand, ast.Constant)
            and type(node.operand.value) is int
        ):
            return self.integer(node.operand.value * (-1 if isinstance(node.op, ast.USub) else 1))
        if isinstance(node, ast.Name) and node.id in self.expressions:
            expr = self.expressions[node.id]
            if expr[0] in ("big", "range", "number", "iter"):
                return expr
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id not in self.imports
            and not node.keywords
        ):
            name = node.func.id
            args = [syntax._literal(a, self.bindings) for a in node.args]
            if name == "range" and 1 <= len(args) <= 3:
                return ["range", args]
            if (
                name == "float"
                and len(args) == 1
                and type(args[0]) is str
                and args[0] in ("inf", "-inf", "nan")
            ):
                return ["number", args[0]]
            if name == "iter" and len(args) == 1 and type(args[0]) in (list, dict, str):
                return ["iter", args[0]]
        return ["input", syntax._literal(node, self.bindings)]

    @staticmethod
    def integer(value):
        if value.bit_length() > 256:
            raise ValueError
        return ["big", str(value)] if value.bit_length() > 53 else ["input", value]

    def args(self, node, depth):
        if len(node.args) + len(node.keywords) > 48:
            raise ValueError

        def value(x):
            try:
                return self.literal(x)
            except ValueError:
                return self.read(x, depth + 1)

        args = [value(x) for x in node.args]
        kw = {k.arg: value(k.value) for k in node.keywords}
        if None in kw or len(kw) != len(node.keywords):
            raise ValueError
        return args, kw

    def read(self, node, depth=0):
        if depth > 8:
            raise ValueError

        def part(x):
            return self.read(x, depth + 1)

        if isinstance(node, ast.Name) and node.id in self.expressions:
            return self.expressions[node.id]
        if isinstance(node, ast.Subscript):
            base = part(node.value)
            sub = node.slice
            if isinstance(sub, ast.Slice):
                items = [
                    syntax._literal(x, self.bindings) if x is not None else None
                    for x in (sub.lower, sub.upper, sub.step)
                ]
                return ["slice", base, items]
            return ["index", base, syntax._literal(sub, self.bindings)]
        if isinstance(node, ast.Attribute):
            return ["attribute", part(node.value), node.attr]
        if isinstance(node, ast.Compare) and len(node.ops) == 1 and type(node.ops[0]) in COMPARE:
            return ["compare", COMPARE[type(node.ops[0])], part(node.left), part(node.comparators[0])]
        if not isinstance(node, ast.Call):
            raise ValueError
        fn = node.func
        if isinstance(fn, ast.Name) and fn.id not in self.imports and fn.id in VIEWS:
            if len(node.args) != 1 or node.keywords:
                raise ValueError
            return ["view", fn.id, part(node.args[0])]
        args, kw = self.args(node, depth)
        if isinstance(fn, ast.Attribute) and (
            isinstance(fn.value, ast.Call)
            or isinstance(fn.value, ast.Name)
            and fn.value.id in self.expressions
        ):
            return ["method", part(fn.value), fn.attr, args, kw]
        return ["call", syntax._name(fn, self.imports), args, kw]

    def item(self, node):
        expected = None
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "print"
            and "print" not in self.imports
        ):
            if len(node.args) != 1 or node.keywords:
                raise ValueError
            node = node.args[0]
        return self.read(node), expected

    def assertion(self, node):
        if (
            isinstance(node, ast.Compare)
            and len(node.ops) == 1
            and isinstance(node.ops[0], (ast.Eq, ast.Is))
        ):
            for expr, lit in ((node.left, node.comparators[0]), (node.comparators[0], node.left)):
                try:
                    value = syntax._literal(lit, self.bindings)
                    if isinstance(node.ops[0], ast.Is) and value is not None and type(value) is not bool:
                        continue
                    return self.read(expr), {"status": "ok", "value": value}
                except ValueError:
                    pass
        if isinstance(node, ast.Compare):
            return self.read(node), {"status": "ok", "value": True}
        raise ValueError

    def rows(self, tree, offset):
        for stmt in tree.body:
            if isinstance(stmt, (ast.Import, ast.ImportFrom)):
                for part in stmt.names:
                    if part.name == "*":
                        self.__init__()
                        continue
                    local = part.asname or part.name.split(".")[0]
                    self.unbind(local)
                    if isinstance(stmt, ast.Import):
                        self.imports[local] = part.name if part.asname else local
                    elif stmt.module and not stmt.level:
                        self.imports[local] = stmt.module + "." + part.name
                continue
            assigned = None
            if (
                isinstance(stmt, ast.Assign)
                and len(stmt.targets) == 1
                and isinstance(stmt.targets[0], ast.Name)
            ):
                assigned = stmt.targets[0].id
            elif isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
                assigned = stmt.target.id
            if assigned:
                try:
                    stored = self.literal(stmt.value)
                    if not syntax._size_ok(stored):
                        raise ValueError
                    self.unbind(assigned)
                    if stored[0] == "input":
                        self.bindings[assigned] = stored[1]
                    else:
                        self.expressions[assigned] = stored
                    continue
                except (ValueError, TypeError, OverflowError, RecursionError):
                    pass
            try:
                if isinstance(stmt, ast.Assert):
                    expr, expected = self.assertion(stmt.test)
                elif isinstance(stmt, ast.Expr) or assigned:
                    expr, expected = self.item(stmt.value)
                else:
                    # Do not substitute values through conditional logic, loops or mutations.
                    self.bindings.clear()
                    self.expressions.clear()
                    for n in ast.walk(stmt):
                        if isinstance(n, ast.Name) and isinstance(n.ctx, (ast.Store, ast.Del)):
                            self.unbind(n.id)
                    continue
                if not syntax._size_ok([expr, expected]):
                    raise ValueError
                if assigned:
                    self.unbind(assigned)
                    self.expressions[assigned] = expr
                yield {
                    "line": stmt.lineno + offset,
                    "end": stmt.end_lineno + offset,
                    "tree": expr,
                    "expected": expected,
                    "assigned": bool(assigned),
                }
            except (ValueError, TypeError, OverflowError, RecursionError):
                if assigned:
                    self.unbind(assigned)


def main():
    resource.setrlimit(resource.RLIMIT_CPU, (2, 2))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    if sys.platform.startswith("linux"):
        resource.setrlimit(resource.RLIMIT_AS, (256 << 20, 256 << 20))
    text = sys.stdin.buffer.read(128001).decode()
    if len(text) > 32000:
        raise ValueError
    if sys.argv[1:] == ["call"]:
        node = ast.parse(text.strip(), mode="eval").body
        result = Block().read(node)
        if not syntax._size_ok(result):
            raise ValueError
        print(json.dumps(result, allow_nan=False))
        return
    seen = 0
    for lines in syntax._parts(text):
        if not lines:
            continue
        block = Block()
        for tree, offset in syntax._chunks(lines):
            for item in block.rows(tree, offset):
                print(json.dumps(item, allow_nan=False))
                seen += 1
                if seen >= LIMIT:
                    return


if __name__ == "__main__":
    main()

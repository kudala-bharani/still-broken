"""Recognize small Python test bodies and comparisons in an isolated parser.

Return data to the parent only. No report is compiled, imported or evaluated.
"""

from __future__ import annotations

import ast
import io
import json
from pathlib import Path
import re
import resource
import sys
import tokenize

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workbench import bindings, expressions as syntax, notation

_OPERATORS = {ast.In: "in", ast.NotIn: "not in", ast.Is: "is", ast.IsNot: "is not", **notation.COMPARE}
_EXCEPTIONS = (TypeError, ValueError, SyntaxError, RecursionError, OverflowError)


class Pattern(notation.Block):
    """The grammar is parsed here, then checked independently in the parent."""

    def read(self, node, depth=0):
        if depth > 8:
            raise ValueError
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "reversed"
            and node.func.id not in self.imports
            and len(node.args) == 1
            and not node.keywords
        ):
            return ["reverse", self.read(node.args[0], depth + 1)]
        if isinstance(node, ast.Compare) and len(node.ops) == 1 and type(node.ops[0]) in _OPERATORS:
            try:
                literal = syntax._literal(node.comparators[0], self.bindings)
            except ValueError:
                pass
            else:
                return [
                    "predicate",
                    _OPERATORS[type(node.ops[0])],
                    self.read(node.left, depth + 1),
                    literal,
                ]
        return super().read(node, depth)

    def assertion(self, node):
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            return ["view", "bool", self.read(node.operand)], {"status": "ok", "value": False}
        if isinstance(node, (ast.Call, ast.Name, ast.Attribute, ast.Subscript)):
            return ["view", "bool", self.read(node)], {"status": "ok", "value": True}
        return super().assertion(node)


def _assertion(stmt):
    """Translate the literal assertion in a unittest method without running a test class."""
    if not isinstance(stmt, ast.Expr) or not isinstance(stmt.value, ast.Call):
        return stmt
    call = stmt.value
    if not (
        isinstance(call.func, ast.Attribute)
        and isinstance(call.func.value, ast.Name)
        and call.func.value.id == "self"
        and not call.keywords
    ):
        return stmt
    op = call.func.attr
    args = call.args
    if op in ("assertEqual", "assertIs", "assertIn", "assertNotIn") and len(args) == 2:
        token = {"assertEqual": ast.Eq, "assertIs": ast.Is, "assertIn": ast.In, "assertNotIn": ast.NotIn}[
            op
        ]
        expr = ast.Compare(left=args[0], ops=[token()], comparators=[args[1]])
    elif op in ("assertTrue", "assertFalse", "assertIsNone") and len(args) == 1:
        expr = args[0]
        if op == "assertIsNone":
            expr = ast.Compare(left=expr, ops=[ast.Is()], comparators=[ast.Constant(value=None)])
        elif op == "assertFalse":
            expr = ast.UnaryOp(op=ast.Not(), operand=expr)
    else:
        return stmt
    return ast.copy_location(ast.Assert(test=expr, msg=None), stmt)


def _methods(tree):
    """Inspect straight-line test methods only. Skip setup hooks and overridden assertions."""
    imports = {}
    for stmt in tree.body:
        if isinstance(stmt, ast.Import):
            for alias in stmt.names:
                imports[alias.asname or alias.name.split(".")[0]] = alias.name
        elif isinstance(stmt, ast.ImportFrom) and stmt.module and not stmt.level:
            for alias in stmt.names:
                imports[alias.asname or alias.name] = stmt.module + "." + alias.name
        elif (
            isinstance(stmt, ast.ClassDef)
            and len(stmt.bases) == 1
            and not stmt.decorator_list
            and not stmt.keywords
        ):
            try:
                base = syntax._name(stmt.bases[0], imports)
            except ValueError:
                continue
            if base != "unittest.TestCase" or any(
                not (isinstance(n, ast.FunctionDef) and n.name.startswith("test"))
                and not (isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant))
                for n in stmt.body
            ):
                continue
            for method in stmt.body:
                if not isinstance(method, ast.FunctionDef) or method.decorator_list:
                    continue
                params = [n.arg for n in ast.walk(method.args) if isinstance(n, ast.arg)]
                if params != ["self"]:
                    continue
                # A missing fixture, transformation or mutation might change the asserted input.
                prefix = []
                for s in method.body:
                    converted = _assertion(s)
                    if isinstance(converted, ast.Assert):
                        yield imports.copy(), ast.Module(body=[*prefix, converted], type_ignores=[])
                        break
                    if not isinstance(s, (ast.Import, ast.ImportFrom, ast.Assign, ast.AnnAssign)):
                        break
                    if isinstance(s, ast.Assign) and (
                        len(s.targets) != 1 or not isinstance(s.targets[0], ast.Name)
                    ):
                        break
                    prefix.append(s)
        else:
            for node in ast.walk(stmt):
                if isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Del, ast.Store)):
                    imports[node.id] = None


def _richer(tree):
    if type(tree) is not list:
        return False
    if tree and tree[0] in ("reverse", "predicate"):
        return True
    return any(_richer(p) for p in tree)


def _session(lines):
    """Recognize inputs after prompts. A printed constructor is never another input."""
    state = Pattern()
    locations = {n: line for n, line in lines}
    for n, line in lines:
        if not (start := re.match(r"^\s*>>>\s+(.{1,3200})$", line)):
            continue
        try:
            tree = ast.parse(start[1].strip())
            if len(tree.body) != 1:
                state = Pattern()
                continue
            for row in state.rows(tree, n - 1):
                if isinstance(tree.body[0], ast.Expr) and (n + 1) in locations:
                    # print() loses the type and repr of its argument. A numeric
                    # display could just as well have come from a string.
                    expr = tree.body[0].value
                    if (
                        isinstance(expr, ast.Call)
                        and isinstance(expr.func, ast.Name)
                        and expr.func.id == "print"
                    ):
                        continue
                    yield row, locations[n + 1].strip()
        except _EXCEPTIONS:
            state = Pattern()


def _transcripts(text):
    """Only attach a labeled desired output to the same fully bound earlier input."""
    inputs = {}
    all_lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    for lines in syntax._parts(text):
        if not lines or not any(line.lstrip().startswith(">>>") for _, line in lines):
            continue
        start = lines[0][0] - 1
        context = [s.strip() for s in all_lines[max(0, start - 5) : start - 1] if s.strip()]
        label = context[-1] if context else ""
        expected = bool(
            re.fullmatch(
                r"(?:#+\s*)?(?:expected|desired)(?:\s+(?:result|output|behavior))?\s*:?", label, re.I
            )
        )
        for row, output in _session(lines):
            key = json.dumps(row["tree"], ensure_ascii=True, allow_nan=False)
            if not expected:
                if output and not output.startswith((">>>", "...")):
                    inputs[key] = output
                continue
            if key not in inputs or inputs[key] == output or len(output) > 400:
                continue
            try:
                wanted = syntax._literal(ast.parse(output, mode="eval").body, {})
                if not syntax._size_ok(wanted):
                    continue
                tree = row["tree"]
                if wanted is None or type(wanted) is bool:
                    tree = ["predicate", "is", tree, wanted]
                    wanted = True
                yield {
                    **row,
                    "kind": "transcript",
                    "tree": tree,
                    "expected": {"status": "ok", "value": wanted},
                    "end": row["line"] + 1,
                }
            except _EXCEPTIONS:
                continue


def reports(text):
    count = 0
    for item in _transcripts(text):
        yield item
        count += 1
        if count >= 24:
            return
    for lines in syntax._parts(bindings.blank(text, bindings.outputs(text))):
        if not lines:
            continue
        state = Pattern()
        for tree, offset in syntax._chunks(lines):
            for imports, block in _methods(tree):
                method = Pattern()
                method.imports.update(imports)
                for row in method.rows(block, offset):
                    if row["expected"] is not None:
                        yield {**row, "kind": "unittest"}
                        count += 1
                        if count >= 24:
                            return
            for row in state.rows(tree, offset):
                if _richer(row["tree"]) or row["expected"] is not None:
                    yield {**row, "kind": "expression"}
                    count += 1
                    if count >= 24:
                        return


def _failure(lines, item):
    if not item["expected"] or item["line"] != item["end"]:
        return False
    source = lines[item["line"] - 1].strip()
    try:
        return any(
            token.type == tokenize.COMMENT
            and re.fullmatch(
                r"#\s*(?:fails|failing|this fails|fails here|fails now)[.!]?", token.string.strip(), re.I
            )
            for token in tokenize.generate_tokens(io.StringIO(source).readline)
        )
    except (tokenize.TokenError, IndentationError):
        return False


def main():
    resource.setrlimit(resource.RLIMIT_CPU, (2, 2))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    if sys.platform.startswith("linux"):
        resource.setrlimit(resource.RLIMIT_AS, (256 << 20, 256 << 20))
    text = sys.stdin.buffer.read(128001).decode()
    if len(text) > 32000:
        raise ValueError
    if sys.argv[1:] == ["blocked"]:
        print(*bindings.blocked_lines(text))
    elif sys.argv[1:] == ["report"]:
        lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
        for item in reports(text):
            item["failing"] = _failure(lines, item)
            print(json.dumps(item, allow_nan=False))
    elif sys.argv[1:] == ["call"]:
        tree = Pattern().read(ast.parse(text.strip(), mode="eval").body)
        if not syntax._size_ok(tree):
            raise ValueError
        print(json.dumps(tree, allow_nan=False))
    else:
        raise ValueError


if __name__ == "__main__":
    try:
        main()
    except _EXCEPTIONS:
        sys.exit(1)

"""Read literal examples from Markdown in a disposable, bounded AST parser.

Only describes observed syntax. Never compile, evaluate, import from or run a report.
"""

from __future__ import annotations

import ast
import itertools
import json
import math
import re
import resource
import sys
import textwrap

MAX_CALLS = 40


def _parts(text):
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    outside = []
    fence = ""
    block = []
    for loc, raw in enumerate(lines, 1):
        line = re.sub(r"^\s*> (?!>)", "", raw)
        if fence:
            if line.lstrip().startswith(fence):
                fence = ""
                yield block
                block = []
            else:
                block.append((loc, line))
            continue
        opening = re.match(r"^\s*(`{3,}|~{3,})[\w.+ -]*$", line)
        if opening:
            fence = opening[1]
            if outside:
                yield outside
                outside = []
            continue
        outside.append((loc, line))
    if block:
        yield block
    if outside:
        yield outside


def _chunks(lines):
    code = []
    for loc, line in lines:
        match = re.match(r"^\s*(?:>>>|In \[\d+\]:|\.\.\.) (.*)$", line)
        code.append(match[1] if match else line)
    cleaned = textwrap.dedent("\n".join(code))
    try:
        yield ast.parse(cleaned), lines[0][0] - 1
        return
    except (SyntaxError, ValueError, OverflowError, RecursionError):
        pass
    for (loc, _), line in zip(lines, code):
        line = line.strip()
        if len(line) > 5500 or not line or line.startswith(("#", "Traceback ")):
            continue
        pieces = [line, *re.findall(r"(?<!`)`([^`\n]{1,2048})`(?!`)", line)]
        for position, snippet in enumerate(pieces[:9]):
            try:
                tree = ast.parse(snippet.strip())
            except (SyntaxError, ValueError, OverflowError, RecursionError):
                continue
            yield tree, loc - 1
            if position == 0:
                break


def _literal(node, bindings, level=0):
    if level > 10:
        raise ValueError

    def sub(value):
        return _literal(value, bindings, level + 1)

    if isinstance(node, ast.Name) and node.id in bindings:
        return bindings[node.id]
    if isinstance(node, ast.Constant):
        value = node.value
        if type(value) is bytes:
            return {"$kind": "bytes", "hex": value.hex()}
        if type(value) is int and value.bit_length() > 53:
            raise ValueError
        if type(value) is float and not math.isfinite(value):
            raise ValueError
        if value is None or type(value) in (bool, int, float, str):
            return value
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        value = sub(node.operand)
        if type(value) in (int, float):
            return -value if isinstance(node.op, ast.USub) else value
    if isinstance(node, (ast.Tuple, ast.List)) and len(node.elts) <= 128:
        result = [sub(v) for v in node.elts]
        return result if isinstance(node, ast.List) else {"$kind": "tuple", "items": result}
    if isinstance(node, ast.Dict) and len(node.keys) <= 128:
        keys = [sub(k) for k in node.keys]
        if all(type(k) is str and k != "$kind" for k in keys) and len(set(keys)) == len(keys):
            return {k: sub(v) for k, v in zip(keys, node.values)}
    raise ValueError


def _size_ok(item):
    # Bound even repeated references to nested literal bindings.
    budget = 16384
    todo = [item]
    while todo:
        value = todo.pop()
        budget -= 1 + len(value) if type(value) is str else 1
        if budget < 0:
            return False
        if isinstance(value, dict):
            todo.extend(value.keys())
            todo.extend(value.values())
        if isinstance(value, list):
            todo.extend(value)
    return True


def _name(node, imports):
    if isinstance(node, ast.Name):
        name = imports.get(node.id, node.id)
        if name is None:
            raise ValueError
        return name
    if isinstance(node, ast.Attribute):
        return _name(node.value, imports) + "." + node.attr
    raise ValueError


def _arguments(node, bindings):
    if len(node.args) > 128 or len(node.keywords) > 128:
        raise ValueError
    args = [_literal(arg, bindings) for arg in node.args]
    kwargs = {k.arg: _literal(k.value, bindings) for k in node.keywords}
    if None in kwargs or len(kwargs) != len(node.keywords):
        raise ValueError
    return args, kwargs


def _call(node, imports, bindings, objects, depth=0):
    if depth > 3:
        raise ValueError

    def sub(child):
        return _call(child, imports, bindings, objects, depth + 1)

    if isinstance(node, ast.Name) and node.id in objects:
        return dict(objects[node.id])
    if isinstance(node, ast.Attribute):
        call = sub(node.value)
        if "observe" in call:
            raise ValueError
        return dict(call, observe="attr:" + node.attr)
    if not isinstance(node, ast.Call):
        raise ValueError
    func = node.func
    if (
        isinstance(func, ast.Name)
        and func.id in ("list", "str", "sorted")
        and func.id not in imports
        and len(node.args) == 1
        and not node.keywords
    ):
        call = sub(node.args[0])
        if "observe" in call:
            raise ValueError
        return dict(call, observe=func.id)
    args, kwargs = _arguments(node, bindings)
    if isinstance(func, ast.Attribute) and (
        isinstance(func.value, ast.Call) or isinstance(func.value, ast.Name) and func.value.id in objects
    ):
        call = sub(func.value)
        if "method" in call or "observe" in call:
            raise ValueError
        return dict(call, method=func.attr, method_args=args, method_kwargs=kwargs)
    target = _name(func, imports)
    if target.split(".")[0] in bindings:
        raise ValueError
    return {"target": target, "args": args, "kwargs": kwargs}


def _expected(node, bindings):
    return {"status": "ok", "value": _literal(node, bindings)}


def _unpack(expr, bindings):
    def handle(operation, expected, identity):
        if identity and expected["value"] is not None and type(expected["value"]) is not bool:
            return operation, None
        return operation, expected

    if isinstance(expr, ast.Compare) and len(expr.ops) == 1 and isinstance(expr.ops[0], (ast.Eq, ast.Is)):
        other = expr.comparators[0]
        try:
            return handle(expr.left, _expected(other, bindings), isinstance(expr.ops[0], ast.Is))
        except ValueError:
            return handle(other, _expected(expr.left, bindings), isinstance(expr.ops[0], ast.Is))
    if (
        isinstance(expr, ast.Call)
        and isinstance(expr.func, ast.Attribute)
        and isinstance(expr.func.value, ast.Name)
        and expr.func.value.id == "self"
        and expr.func.attr in ("assertEqual", "assertIs")
    ):
        if len(expr.args) == 2:
            return handle(expr.args[0], _expected(expr.args[1], bindings), expr.func.attr == "assertIs")
    return expr, None


def _shadows(stmt, imports):
    for node in ast.walk(stmt):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            imports[node.name] = None
        if isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
            imports[node.id] = None


def _statements(body, imports, bindings, objects, offset, inside=False):
    for stmt in body:
        # Only straight-line literal bindings are supported. Any unmodeled
        # update invalidates assumptions, including mutable aliases.
        if not isinstance(
            stmt, (ast.Expr, ast.Assert, ast.Import, ast.ImportFrom, ast.Assign, ast.FunctionDef, ast.With)
        ):
            bindings.clear()
            objects.clear()
            _shadows(stmt, imports)
            continue
        if isinstance(stmt, ast.Assign) and (
            len(stmt.targets) != 1 or not isinstance(stmt.targets[0], ast.Name)
        ):
            bindings.clear()
            objects.clear()
            _shadows(stmt, imports)
            continue
        capture = None
        try:
            if isinstance(stmt, ast.ImportFrom) and not stmt.level and stmt.module:
                for item in stmt.names:
                    bindings.pop(item.asname or item.name, None)
                    objects.pop(item.asname or item.name, None)
                    imports[item.asname or item.name] = stmt.module + "." + item.name
                continue
            if isinstance(stmt, ast.Import):
                for item in stmt.names:
                    bindings.pop(item.asname or item.name.split(".")[0], None)
                    objects.pop(item.asname or item.name.split(".")[0], None)
                    imports[item.asname or item.name.split(".")[0]] = (
                        item.name if item.asname else item.name.split(".")[0]
                    )
                continue
            if isinstance(stmt, ast.FunctionDef):
                imports[stmt.name] = None
                objects.pop(stmt.name, None)
                bindings.pop(stmt.name, None)
                if not inside and stmt.name.startswith("test"):
                    local = imports.copy()
                    params = {arg.arg for arg in ast.walk(stmt.args) if isinstance(arg, ast.arg)}
                    local.update({p: None for p in params if p != "self"})
                    yield from _statements(
                        stmt.body,
                        local,
                        {k: v for k, v in bindings.items() if k not in params},
                        {k: v for k, v in objects.items() if k not in params},
                        offset,
                        True,
                    )
                continue
            expected = None
            authority = "example"
            target = ""
            if (
                isinstance(stmt, ast.Assign)
                and len(stmt.targets) == 1
                and isinstance(stmt.targets[0], ast.Name)
            ):
                target = stmt.targets[0].id
                try:
                    value = _literal(stmt.value, bindings)
                    if not _size_ok(value):
                        raise ValueError
                    bindings[target] = value
                    objects.pop(target, None)
                    imports[target] = None
                    continue
                except ValueError:
                    bindings.pop(target, None)
                    objects.pop(target, None)
                    imports[target] = None
                expr = stmt.value
            elif isinstance(stmt, (ast.Expr, ast.Assert)):
                expr = stmt.test if isinstance(stmt, ast.Assert) else stmt.value
                if (
                    isinstance(stmt, ast.Expr)
                    and isinstance(expr, ast.Call)
                    and isinstance(expr.func, ast.Name)
                    and expr.func.id == "print"
                    and "print" not in imports
                    and len(expr.args) == 1
                    and not expr.keywords
                ):
                    expr = expr.args[0]
                expr, comparison = _unpack(expr, bindings)
                if (
                    isinstance(stmt, ast.Assert)
                    or isinstance(stmt, ast.Expr)
                    and isinstance(stmt.value, ast.Call)
                    and comparison
                ):
                    expected = comparison
                    if expected:
                        authority = "assertion"
            elif (
                isinstance(stmt, ast.With)
                and len(stmt.items) == len(stmt.body) == 1
                and isinstance(stmt.body[0], ast.Expr)
            ):
                checker = stmt.items[0].context_expr
                if (
                    not isinstance(checker, ast.Call)
                    or len(checker.args) != 1
                    or checker.keywords
                    or not isinstance(checker.args[0], ast.Name)
                    or _name(checker.func, imports) not in ("pytest.raises", "self.assertRaises")
                ):
                    continue
                expr = stmt.body[0].value
                expected = {"status": "exception", "exception": checker.args[0].id}
                authority = "assertion"
            else:
                continue
            call = _call(expr, imports, bindings, objects)
            if not _size_ok([call, expected]):
                continue
            if target:
                capture = (target, call)
            yield {
                "call": call,
                "expected": expected,
                "source": authority,
                "line": offset + stmt.lineno,
                "end": offset + stmt.end_lineno,
            }
        except (OverflowError, ValueError, RecursionError):
            continue
        finally:
            if isinstance(stmt, ast.With) or any(
                isinstance(n, (ast.NamedExpr, ast.Delete)) for n in ast.walk(stmt)
            ):
                bindings.clear()
                objects.clear()
                _shadows(stmt, imports)
            elif any(isinstance(n, ast.Call) for n in ast.walk(stmt)):
                used = {n.id for n in ast.walk(stmt) if isinstance(n, ast.Name)}
                if objects.keys() & used or any(
                    isinstance(bindings.get(name), (list, dict)) for name in used
                ):
                    # A call may mutate a list, dictionary or an existing instance.
                    objects.clear()
                    for key in list(bindings):
                        if isinstance(bindings[key], (list, dict)):
                            del bindings[key]
            if capture:
                objects[capture[0]] = capture[1]


def examples(text):
    for block in itertools.islice(_parts(text), 80):
        if not block:
            continue
        imports, bindings, objects = {}, {}, {}
        for tree, offset in itertools.islice(_chunks(block), 320):
            yield from _statements(tree.body, imports, bindings, objects, offset)


def main():
    resource.setrlimit(resource.RLIMIT_CPU, (2, 2))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    if sys.platform.startswith("linux"):
        resource.setrlimit(resource.RLIMIT_AS, (256 << 20, 256 << 20))
    text = sys.stdin.buffer.read(128001).decode()
    if len(text) > 32000:
        raise ValueError
    if sys.argv[1:] == ["--literal"]:
        node = ast.parse(text.strip(), mode="eval").body
        result = _literal(node, {})
        if not _size_ok(result):
            raise ValueError
        print(json.dumps(result, allow_nan=False, separators=(",", ":")))
        return
    if sys.argv[1:] == ["--call"]:
        node = ast.parse(text.strip(), mode="eval").body
        result = _call(node, {}, {}, {})
        if not _size_ok(result):
            raise ValueError
        print(json.dumps(result, allow_nan=False, separators=(",", ":")))
        return
    budget = 160000
    for result in itertools.islice(examples(text), MAX_CALLS):
        raw = json.dumps(result, allow_nan=False, separators=(",", ":"))
        budget -= len(raw) + 1
        if budget < 0:
            break
        print(raw)


if __name__ == "__main__":
    main()

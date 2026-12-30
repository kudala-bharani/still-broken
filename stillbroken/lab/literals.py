"""Decode a small data language. No object construction, code evaluation or attribute access."""

from __future__ import annotations

import ast
import math

_CONSTANTS = {"true": True, "false": False, "null": None}


def validate_value(value) -> None:
    """Bound both size and fan-out, even for reused names and composite keys."""
    budget = 256

    def visit(item, depth):
        nonlocal budget
        budget -= 1
        if budget < 0 or depth > 12:
            raise ValueError("Reduce the size or depth of the example.")
        if item is None or type(item) is bool:
            return
        if type(item) is int and abs(item) <= 10**14:
            return
        if type(item) is float and math.isfinite(item):
            return
        if type(item) is str and len(item) <= 1024 and "\0" not in item:
            item.encode("utf-8")
            return
        if type(item) in (tuple, list):
            for child in item:
                visit(child, depth + 1)
            return
        if type(item) is dict:
            for key, child in item.items():
                if type(key) is not str or key.startswith("__") or len(key) > 128:
                    raise ValueError("Use small public string keys.")
                visit(key, depth + 1)
                visit(child, depth + 1)
            return
        raise ValueError("Only small, finite literal data is supported.")

    visit(value, 0)


def literal(node: ast.AST, bindings: dict[str, object] | None = None):
    """Read literal syntax, JSON constants and optionally previously checked names."""
    budget = 256

    def read(part, depth=0):
        nonlocal budget
        budget -= 1
        if budget < 0 or depth > 12:
            raise ValueError("Reduce the number of literal elements.")
        if isinstance(part, ast.Constant):
            return part.value
        if isinstance(part, ast.Name):
            if part.id in _CONSTANTS:
                return _CONSTANTS[part.id]
            if bindings is not None and part.id in bindings:
                return bindings[part.id]
        if isinstance(part, ast.UnaryOp) and isinstance(part.op, (ast.UAdd, ast.USub)):
            n = read(part.operand, depth + 1)
            if type(n) in (float, int):
                return -n if isinstance(part.op, ast.USub) else n
        if isinstance(part, (ast.List, ast.Tuple)):
            values = [read(elt, depth + 1) for elt in part.elts]
            return tuple(values) if isinstance(part, ast.Tuple) else values
        if isinstance(part, ast.Dict):
            value = {}
            for key, item in zip(part.keys, part.values, strict=True):
                key = read(key, depth + 1)
                if type(key) is not str or key in value:
                    raise ValueError("Use unique string keys.")
                value[key] = read(item, depth + 1)
            return value
        raise ValueError("Use a literal instead of a computed value.")

    result = read(node)
    validate_value(result)
    return result

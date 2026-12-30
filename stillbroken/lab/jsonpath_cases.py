"""Fixed JSONPath readouts for bounded in-memory documents. Never load a report as Python."""

from __future__ import annotations

from copy import deepcopy
import re

from .literals import validate_value

_ADMITTED = frozenset({"parse", "nodes", "find", "update", "update_or_create"})
_READ = frozenset({"core", "extended", "both"})
_OPERATORS = re.compile(r"`(?:this|len|keys|sorted)`")
_WILDCARD = re.compile(r"(?:\[\s*\*\s*\]|\.\*|^(\*)$)")


def _path_bounds(path: str, op: str) -> None:
    if (
        type(path) is not str
        or not 1 <= len(path) <= 320
        or not path.strip()
        or not path.isprintable()
        or "__" in path
        or "=~" in path
        or "`" in _OPERATORS.sub("", path)
        or "\\" in path
    ):
        raise ValueError("Use a short path without regex, escapes or custom operators.")
    if op in ("parse", "nodes"):
        return
    # Repeated roots and unions can multiply the result set. '*' here can
    # only select members, never perform arithmetic or repeat strings.
    if (
        path.count("$") > 1
        or "$" in path[1:]
        or path.count("..") > 1
        or path.count("*") > 5
        or "*" in _WILDCARD.sub("", path)
        or path.count("[") > 12
        or path.count("(") > 8
        or path.count(",") > 4
        or path.count("?") > 3
        or path.count("&") > 4
        or "|" in path
        or "+" in path
        or re.search(r"\b(?:wherenot|where)\b", path)
        or re.search(r"\d{13}", path)
    ):
        raise ValueError("Simplify the path to a bounded property, filter or index lookup.")
    if op.startswith("update"):
        # Creation is allowed only along concrete, bounded keys and indices.
        if not re.fullmatch(r"(?:\$|[A-Za-z_]\w*)(?:\.[A-Za-z_]\w*|\[-?\d{1,2}\]){1,10}", path):
            raise ValueError("Use a concrete path with small indices for writes.")


def _plain(item):
    if type(item) is tuple:
        raise ValueError("Use JSON arrays for arrays.")
    if type(item) is list:
        for child in item:
            _plain(child)
    elif type(item) is dict:
        for child in item.values():
            _plain(child)


def validate(spec: dict) -> None:
    if type(spec) is not dict:
        raise ValueError("Expected a JSONPath measurement.")
    op, mode = spec.get("operation"), spec.get("parser")
    if type(op) is not str or op not in _ADMITTED or type(mode) is not str or mode not in _READ:
        raise ValueError("Unsupported JSONPath operation or parser.")
    keys = {"operation", "parser", "path"}
    if "debug" in spec:
        if mode != "extended" or type(spec["debug"]) is not bool:
            raise ValueError("Only a literal extended parser debug flag is available.")
        keys.add("debug")
    if op not in ("parse", "nodes"):
        keys.add("data")
    if "auto_id_field" in spec:
        field = spec["auto_id_field"]
        if (
            op != "find"
            or type(field) is not str
            or not re.fullmatch(r"[A-Za-z_]\w{0,63}", field)
            or "__" in field
        ):
            raise ValueError("Use a short, public auto ID field for a lookup.")
        keys.add("auto_id_field")
    if op.startswith("update"):
        keys.add("value")
    if set(spec) != keys:
        raise ValueError("Supply exactly the inputs needed for the operation.")
    _path_bounds(spec["path"], op)
    if "auto_id_field" in spec and not re.fullmatch(
        r"(?:\$|[A-Za-z_]\w*)(?:\.[A-Za-z_]\w*|\[(?:\*|-?\d{1,2})\]){0,10}", spec["path"]
    ):
        raise ValueError("Use a simple field or index path with automatic IDs.")
    for field in ("data", "value"):
        if field in spec:
            validate_value(spec[field])
            _plain(spec[field])


def _nodes(expression):
    if type(expression).__name__ == "Child":
        return [*_nodes(expression.left), *_nodes(expression.right)]
    return [type(expression).__name__]


def _snapshot(item):
    # Older versions put a marker object in a dict when a list is created
    # at its root. Never serialize the object's memory address or repr.
    if isinstance(item, dict):
        if any(type(key) is not str for key in item):
            return {
                "__entries": [
                    {
                        "key_type": type(k).__name__,
                        "key": k if type(k) is str else None,
                        "value": _snapshot(v),
                    }
                    for k, v in item.items()
                ]
            }
        return {k: _snapshot(v) for k, v in item.items()}
    if isinstance(item, list):
        return [_snapshot(x) for x in item]
    return item


def _observe(parse, spec):
    phase = "parse"
    try:
        expression = parse(spec["path"], debug=spec["debug"]) if "debug" in spec else parse(spec["path"])
        phase = spec["operation"]
        if phase == "parse":
            return {"accepted": True}
        if phase == "nodes":
            return {"nodes": _nodes(expression)}
        data = deepcopy(spec["data"])
        if phase == "find":
            matches = expression.find(data)
            if len(matches) > 128:
                raise OverflowError("Too many results.")
            result = {
                "matches": [m.value for m in matches],
                "paths": [str(m.full_path) for m in matches],
            }
            if data != spec["data"]:
                result["input_after"] = data
            return result
        value = deepcopy(spec["value"])
        if phase == "update":
            returned = expression.update(data, value)
        else:
            returned = expression.update_or_create(data, value)
        return {"returned": _snapshot(returned), "input_after": _snapshot(data)}
    except (MemoryError, RecursionError, OverflowError, OSError, ImportError):
        raise
    except Exception as exc:
        # 1.4.3 predates JsonPathParserError. Recognize just the parser's
        # documented syntax failures, never an arbitrary worker Exception.
        if (
            type(exc) is Exception
            and phase == "parse"
            and str(exc).startswith(("Parse error at ", "Unknown named operator "))
        ):
            return {"stage": phase, "exception": "Exception"}
        if type(exc).__module__.startswith("jsonpath_ng.") or isinstance(
            exc, (TypeError, ValueError, LookupError, AttributeError, ArithmeticError)
        ):
            return {"stage": phase, "exception": type(exc).__name__}
        raise


def measure(spec: dict) -> dict:
    validate(spec)
    from jsonpath_ng import jsonpath, parse
    from jsonpath_ng.ext import parse as extended

    parsers = {"core": parse, "extended": extended}
    # This is module state. Keep it local to this measurement, including on
    # errors, so a repeat or the post-run control sees the original setting.
    previous = jsonpath.auto_id_field
    try:
        if "auto_id_field" in spec:
            jsonpath.auto_id_field = spec["auto_id_field"]
        return {
            name: _observe(fn, spec) for name, fn in parsers.items() if spec["parser"] in (name, "both")
        }
    finally:
        jsonpath.auto_id_field = previous


def control() -> bool:
    from jsonpath_ng import parse
    from jsonpath_ng.ext import parse as extended

    return all(
        [m.value for m in engine("$.items[1]").find({"items": [0, 7]})] == [7]
        for engine in (parse, extended)
    )


def infer(text: str) -> list[dict]:
    from .jsonpath_extract import extract

    return extract(text)

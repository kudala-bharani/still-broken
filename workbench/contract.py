"""Bind plans to scanned definitions. Keep measured behavior separate from expected behavior."""

from __future__ import annotations

from collections import defaultdict
import hashlib
import inspect
import json
import keyword
import math
import re

from . import isolate


def wire(value) -> bytes:
    # Object insertion order can be visible to the function under test.
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()


def fingerprint(value) -> str:
    return hashlib.sha256(wire(value)).hexdigest()


def validate_expected(item, *, optional=True):
    if item is None and optional:
        return
    if type(item) is not dict:
        raise ValueError("Enter the expected return value or exception.")
    if item.get("status") == "exception" and set(item) == {"status", "exception"}:
        exc = item["exception"]
        if (
            type(exc) is str
            and re.fullmatch("[a-zA-Z][a-zA-Z0-9_]{0,79}", exc)
            and not keyword.iskeyword(exc)
        ):
            return
    if item.get("status") == "ok" and set(item) == {"status", "value"}:
        try:
            if len(wire(item)) <= 32768:
                decode(item["value"])
                return
        except (TypeError, ValueError, RecursionError, OverflowError):
            pass
    raise ValueError("Use a supported JSON value or a simple exception class name.")


def decode(value, depth=0):
    if depth > 12:
        raise ValueError("Nested too deeply.")
    if value is None or type(value) in (str, bool):
        return value
    if type(value) is float and math.isfinite(value) or type(value) is int and value.bit_length() <= 53:
        return value
    if type(value) is list and len(value) <= 128:
        return [decode(v, depth + 1) for v in value]
    if type(value) is dict and len(value) <= 128:
        if "$kind" not in value and all(type(k) is str for k in value):
            return {k: decode(v, depth + 1) for k, v in value.items()}
        if value.get("$kind") == "bytes" and set(value) == {"$kind", "hex"}:
            raw = bytes.fromhex(value["hex"])
            if raw.hex() == value["hex"]:
                return raw
        items = value.get("items")
        if type(items) is list and len(items) <= 128 and set(value) == {"$kind", "items"}:
            if value["$kind"] == "tuple":
                return tuple(decode(v, depth + 1) for v in items)
            if value["$kind"] == "dict" and all(type(pair) is list and len(pair) == 2 for pair in items):
                decoded = {decode(k, depth + 1): decode(v, depth + 1) for k, v in items}
                if len(decoded) == len(items):
                    return decoded
    raise ValueError("Unsupported value.")


def identity(outcome):
    """Exact typed value identity. Ignore metadata, preserve order and scalar types."""
    if outcome["status"] == "ok":
        return wire(["ok", outcome["value"]])
    return wire(["exception", outcome["exception"]])


def matches(left, right):
    return left is not None and right is not None and identity(left) == identity(right)


def format_outcome(outcome):
    if outcome["status"] == "ok":
        return repr(decode(outcome["value"]))
    return f"raises {outcome['exception']}"


def arguments(spec, prefix=""):
    positional = [repr(decode(value)) for value in spec.get(prefix + "args", [])]
    named = [f"{k}={decode(v)!r}" for k, v in spec.get(prefix + "kwargs", {}).items()]
    return ", ".join(positional + named)


def call_text(spec, *, qualified=True):
    isolate.validate_spec(spec)
    name = f"{spec['module']}." if qualified else ""
    call = f"{name}{spec['function']}({arguments(spec)})"
    if "method" in spec:
        call += f".{spec['method']}({arguments(spec, 'method_')})"
    return observe_text(call, spec.get("observe"))


def observe_text(call, mode):
    if not mode:
        return call
    if mode.startswith("attr:"):
        return call + "." + mode[5:]
    return f"{mode}({call})"


def qualified(symbol):
    return ".".join(s for s in (symbol["module"], symbol["owner"], symbol["name"]) if s)


def names(symbol):
    return [qualified(symbol), *symbol["aliases"]]


def _key(row):
    return row["path"], row["line"], qualified(row)


def _bind(row, args, kwargs):
    if row["async"] or row["binding"] in ("class", "static"):
        raise ValueError("Choose a synchronous function, constructor or instance method.")
    if not row.get("signature_known", True):
        return [args, kwargs]
    params = []
    try:
        for p in row["params"]:
            kind = getattr(inspect.Parameter, p["kind"].upper())
            default = inspect.Parameter.empty if p["required"] or p["kind"].startswith("var_") else None
            params.append(inspect.Parameter(p["name"], kind, default=default))
        return dict(inspect.Signature(params).bind(*args, **kwargs).arguments)
    except (ValueError, TypeError):
        raise ValueError("The arguments do not fit the indexed signature.") from None


class Catalog:
    """Exact module and alias matches for untrusted model or browser requests."""

    def __init__(self, snapshot):
        self.snapshot = snapshot
        self.symbols = snapshot.symbols
        self.roots = defaultdict(dict)
        self.methods = defaultdict(dict)
        self.short = defaultdict(set)
        for row in self.symbols:
            if row["kind"] == "method":
                self.methods[(row["module"], row["owner"], row["name"])][_key(row)] = row
                continue
            for ref in names(row):
                self.roots[ref][_key(row)] = row
                self.short[ref.rsplit(".", 1)[-1]].add(qualified(row))

    def resolve(self, target: str, *, short=False):
        variants = self.roots.get(target)
        if not variants and short and "." not in target:
            possible = self.short.get(target, ())
            if len(possible) == 1:
                variants = self.roots.get(next(iter(possible)))
        if not variants or len(variants) != 1:
            raise ValueError("Use one public callable from the indexed source.")
        return next(iter(variants.values()))

    def from_call(self, call):
        target = call.get("target")
        if type(target) is not str:
            raise ValueError("Missing function name.")
        row = self.resolve(target, short=True)
        if target not in names(row):
            target = qualified(row)
        mod, _, fn = target.rpartition(".")
        spec = {"module": mod, "function": fn, **{k: v for k, v in call.items() if k != "target"}}
        self.validate(spec)
        return spec

    def validate(self, spec):
        try:
            isolate.validate_spec(spec)
        except (TypeError, ValueError, UnicodeError, RecursionError, OverflowError):
            raise ValueError("Use a public Python call with bounded, literal inputs.") from None
        row = self.resolve(spec["module"] + "." + spec["function"])
        _bind(row, spec["args"], spec["kwargs"])
        if "method" in spec:
            methods = self.methods.get((row["module"], row["name"], spec["method"]), {})
            if row["kind"] != "class" or len(methods) != 1:
                raise ValueError("The method must belong to the selected public class.")
            row = next(iter(methods.values()))
            _bind(row, spec.get("method_args", []), spec.get("method_kwargs", {}))
        return row

    def operation(self, spec):
        """Comparable identity for aliases and equivalent positional/keyword binding."""
        selected = self.validate(spec)
        root = self.resolve(spec["module"] + "." + spec["function"])
        bound = [_bind(root, spec["args"], spec["kwargs"])]
        if "method" in spec:
            bound.append(_bind(selected, spec.get("method_args", []), spec.get("method_kwargs", {})))
        return qualified(selected), wire(bound)

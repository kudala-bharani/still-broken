"""Closed pydash operation set shared by the proposal reader and the isolated worker.

Only the signatures below can select a package function. The worker rechecks each
argument from scratch. It never receives source, a dotted name or a user callback.
"""

from __future__ import annotations

import json
import re
from collections import UserDict
from collections.abc import ValuesView
from dataclasses import dataclass
from types import MappingProxyType, SimpleNamespace

from .literals import validate_value

# Parameter names must match the public API. A question mark permits omission,
# a star collects positional arguments and a plus requires at least one of them.
_SIGNATURES: dict[str, tuple[str, ...]] = {}


def _register(names: str, signature: str) -> None:
    for name in names.split():
        _SIGNATURES[name] = tuple(signature.split())


_register("compact flatten flatten_deep head initial last tail uniq sorted_uniq duplicates", "array:seq")
_register("chunk", "array:seq size?:size")
_register("flatten_depth", "array:seq depth?:depth")
_register("drop drop_right take take_right", "array:seq n?:offset")
_register("nth", "array:seq pos?:offset")
_register("slice_", "array:seq start?:offset end?:end")
_register("index_of", "array:seq value:data from_index?:offset")
_register("last_index_of", "array:seq value:data from_index?:end")
_register("includes", "collection:search target:data from_index?:offset")
_register("sorted_index sorted_last_index sorted_index_of sorted_last_index_of", "array:seq value:data")
_register("concat interleave zip_", "+arrays:seq")
_register("zip_with", "+arrays:seq iteratee?:zipper")
_register("unzip", "array:rows")
_register("unzip_with", "array:rows iteratee?:zipper")
_register("difference intersection union xor", "array:seq *others:seq")
_register("pull_all_by", "array:list values:seq iteratee?:criterion")
_register("pull_all_with", "array:list values:seq comparator:strict")
_register("sort", "array:list comparator?:compare key?:projection reverse?:boolean")
_register("clone_with clone_deep_with", "value:namespace customizer:scale_int")
_register("uniq_by sorted_uniq_by", "array:seq iteratee?:criterion")
_register("is_equal eq", "value:data other:data")
_register("is_equal_with", "value:data other:data customizer:fallback")
_register("is_match", "obj:data source:data")
_register("is_match_with", "obj:data source:data customizer:comparison")
_register("size", "collection:search")
_register("sort_by", "collection:collection iteratee?:criterion reverse?:boolean")
_register("order_by", "collection:collection keys:fields orders?:orders reverse?:boolean")
_register("max_by min_by", "collection:collection iteratee?:criterion default?:data")
_register("reduce_ reduce_right", "collection:collection iteratee:plus accumulator?:scalar")
_register("to_list", "obj:data split_strings?:boolean")
_register("to_pairs keys values", "obj:collection")
_register("pick", "obj:dict +properties:selection")
_register("pick_by", "obj:dict iteratee?:predicate")
_register("get", "obj:dict path:field default?:data")
_register("has", "obj:dict path:field")
_register("map_", "collection:collection iteratee:projection")
_register("filter_ find find_last every some reject", "collection:collection predicate?:test")
_register("find_index find_last_index", "array:seq predicate?:test")
_register("pluck", "collection:collection path:field")
_register(
    "is_empty is_list is_tuple is_integer is_number is_boolean is_string is_dict is_none", "value:data"
)
_register("ceil floor round_", "x:numeric precision?:precision")
_register("variance std_deviation", "array:numbers")
_register("mean median sum_ min_ max_", "collection:numbers")
_register("clamp", "x:number lower:number upper?:number")
_register("in_range", "value:number start?:number end?:number")
_register(
    "number_format", "number:number scale?:scale decimal_separator?:separator order_separator?:separator"
)
_register("prune", "text:text length?:size omission?:separator")
_register("truncate", "text:text length?:size omission?:separator separator?:separator")
_register(
    "substr_left substr_left_end substr_right substr_right_end count_substr has_substr",
    "text:text subtext:text",
)
_register("starts_with ends_with", "text:text target:text position?:offset")
_register("trim trim_start trim_end", "text:text chars?:text")
_register("chars clean lines lower_first upper_first swap_case to_lower to_upper deburr", "text:text")
_register("camel_case snake_case kebab_case lower_case upper_case start_case words", "text:short_text")
_register("chop chop_right", "text:text step:step")


def _require(ok: bool) -> None:
    if not ok:
        raise ValueError("Use a bounded literal compatible with the reviewed pydash operation.")


def _field(x) -> bool:
    return type(x) is str and re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,62}", x) is not None


def _number(x) -> bool:
    return type(x) in (int, float) and abs(x) <= 10**14


def _decode(x):
    """Restore only the listed input shapes, preserving tuples across JSON."""
    if type(x) is list:
        return [_decode(v) for v in x]
    if type(x) is not dict:
        _require(type(x) in (str, int, float, bool, type(None)))
        if type(x) is str:
            _require(len(x) <= 512 and not x.startswith("__"))
        if type(x) is float:
            _require(_number(x))
        return x
    if "$kind" not in x:
        _require(all(not k.startswith(("_", "$")) and not any(c in k for c in "./\\[]") for k in x))
        return {k: _decode(v) for k, v in x.items()}
    _require(set(x) == {"$kind", "data"} and type(x["$kind"]) is str)
    tag = x["$kind"]
    value = _decode(x["data"])
    if tag == "tuple" and type(value) is list:
        return tuple(value)
    if tag in {"proxy", "userdict"} and type(value) is dict:
        return MappingProxyType(value) if tag == "proxy" else UserDict(value)
    if tag == "range" and type(value) is list:
        _require(1 <= len(value) <= 3 and all(type(n) is int and abs(n) <= 10_000 for n in value))
        _require(len(value) < 3 or value[2] != 0)
        r = range(*value)
        _require(len(r) <= 128)
        return r
    raise ValueError("Unsupported literal container.")


def _raise_comparison(left, right):
    raise RuntimeError("Comparison failed.")


class _FalseDescending:
    """An intentionally false-valued descending comparator for sort."""

    def __bool__(self):
        return False

    def __call__(self, left, right):
        return right - left


def _increment(value, *, increment):
    return value + increment


@dataclass(frozen=True)
class _Partial:
    increment: int
    right: bool

    def bind(self, package):
        binder = getattr(package, "partial_right" if self.right else "partial", None)
        if not callable(binder):
            raise ImportError("The partial adapter is unavailable.")
        return binder(_increment, increment=self.increment)


# Only predefined, non-reflective operations can appear in callback positions.
# No callback text or lambda body is transported to the release worker.
_CALLBACKS = {
    "length": len,
    "absolute": abs,
    "truth": bool,
    "integer": int,
    "not_none": lambda value: value is not None,
    "even": lambda value: value % 2 == 0,
    "type": lambda value: type(value),
    "identity": lambda value: value,
    "true": lambda value, key: True,
    "fallback": lambda left, right: None,
    "strict": lambda left, right: type(left) is type(right) and left == right,
    "plus": lambda left, right: left + right,
    "ascending": lambda left, right: left - right,
    "descending": lambda left, right: right - left,
    "false_descending": _FalseDescending(),
    "raise": _raise_comparison,
}
_ALLOWED = {
    "criterion": ("length", "identity", "type", "absolute", "truth", "integer"),
    "projection": ("length", "identity", "absolute", "truth", "integer"),
    "test": ("truth", "identity", "not_none", "even"),
    "compare": ("ascending", "descending", "false_descending"),
    "plus": ("plus",),
    "zipper": ("plus",),
    "strict": ("strict",),
    "predicate": ("true", "identity"),
    "comparison": ("raise", "strict"),
    "fallback": ("fallback",),
}


def _argument(role: str, raw):
    if role == "namespace":
        _require(type(raw) is dict and set(raw) == {"$kind", "data"} and raw["$kind"] == "namespace")
        fields = raw["data"]
        _require(type(fields) is dict and 1 <= len(fields) <= 12)
        _require(all(_field(k) and type(v) is int and abs(v) <= 10000 for k, v in fields.items()))
        return SimpleNamespace(**fields)
    if role == "scale_int":
        _require(type(raw) is dict and set(raw) == {"$fn", "factor"} and raw["$fn"] == "scale_int")
        factor = raw["factor"]
        _require(type(factor) is int and abs(factor) <= 100)
        return lambda value, *_: value * factor if isinstance(value, int) else None
    if role == "projection" and type(raw) is dict and raw.get("$fn") == "partial_add":
        _require(set(raw) == {"$fn", "increment", "right"})
        _require(
            type(raw["increment"]) is int and abs(raw["increment"]) <= 10000 and type(raw["right"]) is bool
        )
        return _Partial(raw["increment"], raw["right"])
    if type(raw) is dict and set(raw) == {"$fn"}:
        key = raw["$fn"]
        _require(type(key) is str and key in _ALLOWED.get(role, ()))
        return _CALLBACKS[key]
    x = _decode(raw)
    seq = type(x) in (list, tuple, range)
    collection = seq or type(x) in (dict, UserDict, MappingProxyType)
    if role == "data":
        return x
    if role in {"number", "numeric", "numbers", "scalar"}:
        _require(
            (role != "numbers" and _number(x))
            or (role in {"numbers", "numeric"} and seq and all(_number(v) for v in x))
            or (role == "scalar" and type(x) is str)
        )
    elif role in {"size", "offset", "precision", "scale", "step", "depth", "end"}:
        if role == "end" and x is None:
            return x
        low, high = {
            "offset": (-10_000, 10_000),
            "end": (-10_000, 10_000),
            "size": (0, 1024),
            "depth": (-1, 12),
            "step": (1, 1024),
            "precision": (-12, 12),
            "scale": (0, 12),
        }[role]
        _require(type(x) is int and low <= x <= high)
    elif role in {"text", "short_text", "separator"}:
        _require(type(x) is str and len(x) <= {"text": 512, "short_text": 128, "separator": 32}[role])
    elif role == "seq":
        _require(seq)
    elif role == "rows":
        _require(seq and all(type(v) in (list, tuple) for v in x))
    elif role == "list":
        _require(type(x) is list)
    elif role == "dict":
        _require(type(x) is dict and all(_field(k) for k in x))
    elif role == "collection":
        _require(collection)
    elif role == "search":
        _require(collection or type(x) is str)
    elif role == "boolean":
        _require(type(x) is bool)
    elif role == "orders":
        _require(x is None or type(x) is bool or (seq and all(type(v) is bool for v in x)))
    elif role in {"field", "criterion", "projection"}:
        _require(_field(x) or (role == "criterion" and x is None))
    elif role in {"fields", "selection"}:
        if role == "selection" and _field(x):
            return x
        _require(
            seq
            and len(x) <= 16
            and all(
                _field(v[1:] if role == "fields" and type(v) is str and v.startswith("-") else v) for v in x
            )
        )
    elif role in {"predicate", "zipper", "compare", "test"}:
        _require(x is None)
    else:
        raise ValueError("A reviewed callback is required.")
    return x


def _prepare(spec):
    validate_value(spec)
    _require(type(spec) is dict and set(spec) == {"function", "args", "kwargs"})
    name, args, kwargs = spec["function"], spec["args"], spec["kwargs"]
    _require(type(name) is str and name in _SIGNATURES)
    _require(type(args) is list and type(kwargs) is dict and len(args) + len(kwargs) <= 12)
    _require(len(json.dumps(spec, ensure_ascii=False, separators=(",", ":")).encode()) <= 4096)
    positional = []
    named = {}
    bound = {}
    for item in _SIGNATURES[name]:
        param, role = item.split(":")
        if param.startswith(("*", "+")):
            rest = args[len(positional) :]
            _require(param.startswith("*") or bool(rest))
            positional.extend(_argument(role, x) for x in rest)
            continue
        key = param.removesuffix("?")
        if len(positional) < len(args):
            value = _argument(role, args[len(positional)])
            positional.append(value)
        elif key in kwargs:
            value = _argument(role, kwargs[key])
            named[key] = value
        else:
            _require(param.endswith("?"))
            continue
        bound[key] = value
    _require(len(positional) == len(args) and named.keys() == kwargs.keys())
    if name in ("reduce_", "reduce_right"):
        c = bound["collection"]
        items = list(c.values()) if isinstance(c, (dict, UserDict, MappingProxyType)) else list(c)
        if "accumulator" in bound:
            items.append(bound["accumulator"])
        _require(all(_number(v) for v in items) or all(type(v) is str for v in items))
    if name == "sort" and bound.get("comparator") is not None:
        _require(all(_number(v) for v in bound["array"]))
    if bound.get("predicate") is _CALLBACKS["even"]:
        values = bound.get("collection", bound.get("array"))
        _require(type(values) in (list, tuple, range) and all(type(v) is int for v in values))
    if any(isinstance(v, _Partial) for v in bound.values()):
        _require(name == "map_" and type(bound["collection"]) in (list, tuple, range))
        _require(all(_number(v) for v in bound["collection"]))
    if name in ("zip_with", "unzip_with") and bound.get("iteratee") is not None:
        rows = positional if name == "zip_with" else bound["array"]
        _require(all(_number(v) or type(v) is str for row in rows for v in row))
    return name, positional, named


def validate(spec: dict) -> None:
    _prepare(spec)


def _result(value):
    if type(value) is SimpleNamespace:
        return {"$kind": "namespace", "data": _result(vars(value))}
    if isinstance(value, ValuesView):
        return {"$kind": "dict_values", "data": [_result(v) for v in value]}
    if type(value) is tuple:
        return {"$kind": "tuple", "data": [_result(v) for v in value]}
    if type(value) is range:
        return {"$kind": "range", "data": [value.start, value.stop, value.step]}
    if type(value) in (UserDict, MappingProxyType):
        tag = "userdict" if type(value) is UserDict else "proxy"
        return {"$kind": tag, "data": _result(dict(value))}
    if type(value) is dict:
        if not all(type(k) is str and not k.startswith(("$", "_")) for k in value):
            raise OverflowError("Unsupported result keys.")
        return {k: _result(v) for k, v in value.items()}
    if type(value) is list:
        return [_result(v) for v in value]
    if type(value) not in (str, int, float, bool, type(None)):
        raise OverflowError("Unsupported pydash result.")
    return value


def measure(spec: dict):
    """Invoke one validated public API with fresh copies of all mutable inputs."""
    name, args, kwargs = _prepare(spec)
    import pydash

    # Only a package call can produce an observed exception. Lookup and encoding
    # failures must surface as a harness error even if they raise ValueError.
    operation = getattr(pydash, name, None)
    if not callable(operation):
        raise ImportError("The selected pydash operation is unavailable.")
    args = [v.bind(pydash) if isinstance(v, _Partial) else v for v in args]
    kwargs = {k: v.bind(pydash) if isinstance(v, _Partial) else v for k, v in kwargs.items()}
    observed = operation(*args, **kwargs)
    try:
        result = _result(observed)
        payload = json.dumps({"value": result}, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        if len(payload.encode()) > 8192:
            raise OverflowError("The measurement exceeds the output limit.")
    except (TypeError, ValueError, LookupError, AttributeError, RuntimeError) as exc:
        raise OverflowError("The measurement could not be encoded.") from exc
    return result


def control() -> bool:
    import pydash

    return pydash.chunk([1, 2, 3], 2) == [[1, 2], [3]]


def infer(text: str) -> list[dict]:
    """The worker needs the operation schema, never the source reader."""
    from .pydash_inputs import proposals

    return proposals(text, _SIGNATURES, validate)

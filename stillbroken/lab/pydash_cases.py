"""Closed pydash operation set shared by the proposal reader and the isolated worker.

Only the signatures below can select a package function. The worker rechecks each
argument from scratch. It never receives source, a dotted name or a user callback.
"""

from __future__ import annotations

import json
import re
from collections import UserDict, defaultdict
from collections.abc import ValuesView
from dataclasses import dataclass
from types import MappingProxyType, SimpleNamespace

from .literals import validate_value
from .unavailable import Unavailable

# Parameter names must match the public API. A question mark permits omission,
# a star collects positional arguments and a plus requires at least one of them.
_SIGNATURES: dict[str, tuple[str, ...]] = {}


def _register(names: str, signature: str) -> None:
    for name in names.split():
        _SIGNATURES[name] = tuple(signature.split())


_register("compact flatten flatten_deep head initial last tail uniq sorted_uniq duplicates", "array:seq")
_register("chunk", "array:seq size?:chunk_size")
_register("flatten_depth", "array:seq depth?:depth")
_register("drop drop_right take take_right", "array:seq n?:offset")
_register("drop_while drop_right_while take_while take_right_while", "array:iterable predicate?:test")
_register("nth", "array:seq pos?:offset")
_register("slice_", "array:seq start?:offset end?:end")
_register("index_of", "array:seq value:data from_index?:offset")
_register("last_index_of", "array:seq value:data from_index?:end")
_register("includes", "collection:search target:data from_index?:offset")
_register("sorted_index sorted_last_index sorted_index_of sorted_last_index_of", "array:seq value:data")
_register("concat", "+arrays:part")
_register("interleave zip_", "+arrays:seq")
_register("zip_with", "+arrays:seq iteratee?:zipper")
_register("unzip", "array:rows")
_register("unzip_with", "array:rows iteratee?:zipper")
_register("difference intersection union xor", "array:seq *others:seq")
_register("difference_by intersection_by union_by xor_by", "array:seq other:seq iteratee:criterion")
_register("difference_with intersection_with union_with xor_with", "array:seq other:seq comparator:strict")
_register("uniq_with", "array:seq comparator:strict")
_register("pull_all_by", "array:list values:seq iteratee?:criterion")
_register("pull_all_with", "array:list values:seq comparator:strict")
_register("sort", "array:list comparator?:compare key?:projection reverse?:boolean")
_register("clone_with clone_deep_with", "value:clone_data customizer:customize")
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
_register("to_dict", "obj:collection")
_register("to_boolean to_integer to_string", "obj:data")
_register("to_number", "obj:data precision?:precision")
_register("to_pairs keys values", "obj:collection")
_register("invert", "obj:invert_input")
_register("invert_by", "obj:invert_input iteratee?:projection")
_register("pick", "obj:pick_input +properties:selection")
_register("pick_by", "obj:pick_by_input iteratee?:predicate")
_register("omit", "obj:omit_input +properties:omit_field")
_register("omit_by", "obj:omit_input iteratee:predicate")
_register("merge", "obj:merge_target +sources:plain_dict")
_register("defaults defaults_deep", "obj:plain_dict +sources:plain_dict")
_register("merge_with", "obj:plain_dict source:plain_dict iteratee:merge_lists")
_register("conforms", "source:conditions obj:public_dict")
_register("get", "obj:readable path:path default?:data")
_register("has", "obj:readable path:path")
_register("to_path", "value:path")
_register("map_", "collection:collection iteratee:projection")
_register("group_by key_by count_by sum_by mean_by", "collection:collection iteratee?:projection")
_register("flat_map", "collection:collection iteratee?:projection")
_register("map_values", "obj:plain_dict iteratee?:projection")
_register("find_key find_last_key", "obj:plain_dict predicate?:test")
_register("filter_ find find_last every some reject partition", "collection:collection predicate?:test")
_register("find_index find_last_index", "array:seq predicate?:test")
_register("pluck", "collection:collection path:field")
_register(
    "is_empty is_list is_tuple is_integer is_number is_boolean is_string is_dict is_none "
    "is_float is_iterable is_nan is_object is_set",
    "value:data",
)
_register("ceil floor round_", "x:numeric precision?:precision")
_register("variance std_deviation", "array:statistics")
_register("random", "start:bound")
_register("retry", "attempts:attempt_count delay:zero on_exception:recorder")
_register("mean median sum_", "collection:numbers")
_register("min_ max_", "collection:numbers default?:data")
_register("add", "a:number b:number")
_register("divide", "dividend:number divisor:number")
_register("multiply", "multiplier:number multiplicand:number")
_register("subtract", "minuend:number subtrahend:number")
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
_register("slugify", "text:short_text separator?:slug_separator")


def _require(ok: bool) -> None:
    if not ok:
        raise ValueError("Use a bounded literal compatible with the reviewed pydash operation.")


def _field(x) -> bool:
    return type(x) is str and re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,62}", x) is not None


def _dotted(x) -> bool:
    return type(x) is str and len(x) <= 128 and x.count(".") < 8 and all(_field(k) for k in x.split("."))


def _index(x) -> bool:
    return type(x) is int and 0 <= x <= 1024


def _path(x) -> bool:
    """A read can traverse public names and small array indices only."""
    if _index(x):
        return True
    if type(x) in (list, tuple):
        return 1 <= len(x) <= 8 and all(_field(k) or _index(k) for k in x)
    if type(x) is not str or not 1 <= len(x) <= 128 or ".." in x:
        return False
    # Reject escapes and empty components instead of normalizing arbitrary DSLs.
    pieces = re.findall(r"[A-Za-z][A-Za-z0-9_]{0,62}|\[[0-9]{1,4}\]|[0-9]{1,4}", x)
    rebuilt = ""
    for key in pieces:
        if key.startswith("["):
            if not _index(int(key[1:-1])):
                return False
        else:
            if key.isdigit() and not _index(int(key)):
                return False
            if rebuilt:
                rebuilt += "."
        rebuilt += key
    return rebuilt == x and len(pieces) <= 8


def _plain(x, *, dotted=False):
    """Copy literal data without accepting encoded constructors or path metadata."""
    if type(x) is list:
        return [_plain(v, dotted=dotted) for v in x]
    if type(x) is dict:
        _require(all((_dotted if dotted else _field)(key) for key in x))
        return {key: _plain(v, dotted=dotted) for key, v in x.items()}
    return _decode(x)


@dataclass(frozen=True)
class _Constant:
    value: object

    def __call__(self):
        return self.value


@dataclass(frozen=True)
class _Equals:
    value: object

    def __call__(self, item):
        return item == self.value


@dataclass(frozen=True)
class _Item:
    """A one-argument projection. No attribute names are evaluated."""

    key: str | int
    mode: str

    def __call__(self, item):
        if self.mode == "get":
            return item.get(self.key)
        return item[self.key]


def _scalar_adapter(raw, kind):
    _require(type(raw) is dict and set(raw) == {"$fn", "value"} and raw["$fn"] == kind)
    value = _decode(raw["value"])
    _require(value is None or type(value) in (bool, str, int, float))
    return _Constant(value) if kind == "constant" else _Equals(value)


def _number(x) -> bool:
    return type(x) in (int, float) and abs(x) <= 10**14


def _integer(raw, digits):
    """Decimal strings preserve exact large integers across JSON clients.

    Only statistics and the chunk size opt in. Never decode these in ordinary
    data, arithmetic, sequence lengths, paths, or callback parameters.
    """
    _require(type(raw) is dict and set(raw) == {"$kind", "data"} and raw["$kind"] == "integer")
    data = raw["data"]
    _require(type(data) is str and re.fullmatch(r"-?[1-9][0-9]{0,511}", data) is not None)
    _require(len(data.removeprefix("-")) <= digits)
    return int(data)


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


class _AttemptRecorder:
    """A fresh fixed callable with an explicit truth value on each run."""

    def __init__(self, truthy):
        self.truthy = truthy
        self.calls = []

    def __bool__(self):
        return self.truthy

    def __call__(self, error, attempt):
        self.calls.append(attempt)


def _increment(value, *, increment):
    return value + increment


@dataclass(frozen=True)
class _Partial:
    increment: int
    right: bool

    def bind(self, package):
        binder = getattr(package, "partial_right" if self.right else "partial", None)
        if not callable(binder):
            raise Unavailable("The partial adapter is unavailable.")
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
    "odd": lambda value: value % 2 != 0,
    "square": lambda value: value * value,
    "none": lambda value: None,
    "type": lambda value: type(value),
    "identity": lambda value: value,
    "first_arg": lambda value, *args: value,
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
    "projection": ("length", "identity", "absolute", "truth", "integer", "square"),
    "test": ("truth", "identity", "not_none", "even", "odd"),
    "compare": ("ascending", "descending", "false_descending"),
    "plus": ("plus",),
    "zipper": ("plus",),
    "strict": ("strict",),
    "predicate": ("true", "identity", "first_arg"),
    "omit_field": ("identity", "first_arg"),
    "comparison": ("raise", "strict"),
    "fallback": ("fallback",),
    "customize": ("none",),
    "legacy": ("square", "identity", "length", "absolute"),
}


def _collection(raw):
    if type(raw) is dict and set(raw) == {"$kind", "data"}:
        tag = raw["$kind"]
        if tag == "dict_values":
            values = _plain(raw["data"])
            _require(type(values) is dict)
            return values.values()
        if tag in ("iterator", "generator"):
            values = _decode(raw["data"])
            _require(type(values) in (list, tuple, range))
            return iter(values) if tag == "iterator" else (item for item in values)
    return None


def _argument(role: str, raw):
    if role == "chunk_size":
        if type(raw) is dict:
            size = _integer(raw, 512)
            _require(size > 1024)
            return size
        role = "size"
    if role == "statistics":
        as_tuple = type(raw) is dict and raw.get("$kind") == "tuple"
        if as_tuple:
            _require(set(raw) == {"$kind", "data"} and type(raw["data"]) is list)
            raw = raw["data"]
        if type(raw) is list:
            items = []
            for item in raw:
                if type(item) is dict:
                    _require(len(raw) <= 32)
                    item = _integer(item, 38)
                    _require(abs(item) > 10**14)
                else:
                    _require(_number(item))
                items.append(item)
            return tuple(items) if as_tuple else items
        role = "numbers"
    if role == "bound":
        _require(_number(raw) and abs(raw) <= 10_000)
        return raw
    if role == "attempt_count":
        _require(type(raw) is int and 1 <= raw <= 5)
        return raw
    if role == "zero":
        _require(type(raw) is int and raw == 0)
        return 0
    if role == "recorder":
        _require(type(raw) is dict and set(raw) == {"$fn", "truthy"})
        _require(raw["$fn"] == "record_attempts" and type(raw["truthy"]) is bool)
        return _AttemptRecorder(raw["truthy"])
    if role in {"pick_input", "pick_by_input", "omit_input"} and type(raw) is list:
        # Some releases first call dict(input). Keep possible generated keys
        # inert even when pairs of characters are interpreted as key/value rows.
        items = _plain(raw)
        _require(all(type(v) in (bool, int, float, type(None)) or _field(v) for v in items))
        return items
    if role == "invert_input":
        _require(type(raw) in (list, dict))
        obj = _plain(raw)
        items = obj.values() if type(obj) is dict else obj
        _require(
            all(
                type(v) in (bool, int, float, type(None))
                or (type(v) is str and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 _-]{0,127}", v))
                for v in items
            )
        )
        return obj
    if role == "pick_by_input":
        role = "public_dict"
    if role == "omit_input":
        role = "plain_dict"
    if role == "readable":
        if type(raw) is dict and raw.get("$kind") == "defaultdict":
            _require(set(raw) == {"$kind", "factory", "data"})
            factories = {"dict": dict, "list": list, "int": int}
            factory = raw["factory"]
            _require(type(factory) is str and factory in factories and type(raw["data"]) is dict)
            return defaultdict(factories[factory], _plain(raw["data"]))
        if type(raw) is dict and raw.get("$kind") == "tuple":
            _require(set(raw) == {"$kind", "data"} and type(raw["data"]) is list)
            return tuple(_plain(raw["data"]))
        _require(type(raw) in (dict, list))
        return _plain(raw, dotted=True)
    if role == "merge_target" and raw is None:
        return None
    if role in {"plain_dict", "public_dict", "conditions", "pick_input", "merge_target"}:
        _require(type(raw) is dict)
        if role == "conditions":
            _require(1 <= len(raw) <= 12 and all(_dotted(k) for k in raw))
            return {k: _scalar_adapter(v, "equals") for k, v in raw.items()}
        if role == "pick_input":
            _require(all(_field(k) for k in raw))
            return {
                k: _scalar_adapter(v, "constant") if type(v) is dict and "$fn" in v else _decode(v)
                for k, v in raw.items()
            }
        return _plain(raw, dotted=role == "public_dict")
    if role == "merge_lists":
        _require(raw == {"$fn": "difference_concat"})
        return raw
    if role in ("collection", "iterable") and (it := _collection(raw)) is not None:
        return it
    if (
        role in ("projection", "criterion", "test")
        and type(raw) is dict
        and raw.get("$fn") in ("item", "get")
    ):
        _require(set(raw) == {"$fn", "key"} and (_field(raw["key"]) or _index(raw["key"])))
        return _Item(raw["key"], raw["$fn"])
    if role == "clone_data":
        if type(raw) is not dict or raw.get("$kind") != "namespace":
            return _plain(raw)
        _require(set(raw) == {"$kind", "data"})
        fields = raw["data"]
        _require(type(fields) is dict and 1 <= len(fields) <= 12)
        _require(all(_field(k) and type(v) is int and abs(v) <= 10000 for k, v in fields.items()))
        return SimpleNamespace(**fields)
    if role == "customize" and type(raw) is dict and raw.get("$fn") == "scale_int":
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
    if role == "test" and type(raw) is dict and raw.get("$fn") == "equals":
        return _scalar_adapter(raw, "equals")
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
    elif role == "slug_separator":
        _require(type(x) is str and x in ("-", "_", ".", " ", ""))
    elif role == "part":
        _require(seq or type(x) in (str, int, float, bool, type(None)))
    elif role in ("seq", "iterable"):
        _require(seq)
    elif role == "rows":
        _require(seq and all(type(v) in (list, tuple) for v in x))
    elif role == "list":
        _require(type(x) is list)
    elif role == "collection":
        _require(collection)
    elif role == "search":
        _require(collection or type(x) is str)
    elif role == "boolean":
        _require(type(x) is bool)
    elif role == "orders":
        _require(x is None or type(x) is bool or (seq and all(type(v) is bool for v in x)))
    elif role == "path":
        _require(_path(x))
    elif role == "omit_field":
        _require(
            _dotted(x)
            or _index(x)
            or (type(x) in (list, tuple) and 1 <= len(x) <= 12 and all(_dotted(k) or _index(k) for k in x))
        )
    elif role in {"field", "criterion", "projection"}:
        _require(_dotted(x) or (role == "criterion" and x is None))
    elif role in {"fields", "selection"}:
        if role == "selection" and (_field(x) or _index(x)):
            return x
        if role == "fields" and type(x) is str and _dotted(x.removeprefix("-")):
            return x
        _require(
            type(x) in (list, tuple)
            and len(x) <= 16
            and all(
                (
                    _dotted(v.removeprefix("-"))
                    if role == "fields" and type(v) is str
                    else _field(v) or (role == "selection" and _index(v))
                )
                for v in x
            )
        )
    elif role in {"predicate", "zipper", "compare", "test"}:
        _require(x is None)
    else:
        raise ValueError("A reviewed callback is required.")
    return x


def _prepare(spec):
    validate_value(spec)
    _require(type(spec) is dict and set(spec) - {"observe"} == {"function", "args", "kwargs"})
    name, args, kwargs = spec["function"], spec["args"], spec["kwargs"]
    _require(type(name) is str and name in _SIGNATURES)
    _require(type(args) is list and type(kwargs) is dict and len(args) + len(kwargs) <= 12)
    _require(len(json.dumps(spec, ensure_ascii=False, separators=(",", ":")).encode()) <= 4096)
    positional = []
    named = {}
    bound = {}
    # Keep old spelling intact. If a wheel removed this keyword, the observed
    # TypeError belongs to that call. Never rewrite it to a modern signature.
    if name in ("min_", "max_") and "callback" in kwargs:
        named["callback"] = _argument("legacy", kwargs["callback"])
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
    if name == "conforms":
        _require(len(positional) == 2 and not named)
    if "other:seq" in _SIGNATURES[name]:
        _require(len(positional) >= 2)
    if name == "merge_with":
        _require(len(positional) >= 2)
    if name in ("pick", "omit"):
        # Integer selectors can only refer to existing list entries. Long or
        # nested paths cannot be synthesized from an out-of-bounds index.
        obj = bound["obj"]
        for fields in positional[1:]:
            if callable(fields):
                _require(name == "omit" and type(obj) is list and len(positional) == 2)
                continue
            for path in fields if type(fields) in (list, tuple) else [fields]:
                if type(obj) is list:
                    _require(_index(path) and path < len(obj))
                    continue
                _require(type(path) is str)
                if name == "pick":
                    continue
                here = obj
                for key in path.split("."):
                    _require(type(here) is dict and key in here)
                    here = here[key]
    if name == "omit_by":
        _require(callable(bound["iteratee"]))
    if name == "pick_by" and type(bound["obj"]) is dict:
        # Distinct roots keep internally reconstructed output fields isolated.
        keys = bound["obj"]
        _require(len({k.partition(".")[0] for k in keys}) == len(keys))
        if any("." in k for k in keys):
            _require(callable(bound.get("iteratee")))
    if name in ("reduce_", "reduce_right"):
        c = bound["collection"]
        source = args[0] if args else kwargs["collection"]
        if type(source) is dict and source.get("$kind") in ("iterator", "generator"):
            # Checking the values must not consume the worker's one-shot input.
            c = _decode(source["data"])
        items = list(c.values()) if isinstance(c, (dict, UserDict, MappingProxyType)) else list(c)
        if "accumulator" in bound:
            items.append(bound["accumulator"])
        _require(all(_number(v) for v in items) or all(type(v) is str for v in items))
    if name == "sort" and bound.get("comparator") is not None:
        _require(all(_number(v) for v in bound["array"]))
    if any(bound.get("predicate") is _CALLBACKS[k] for k in ("even", "odd")):
        values = bound.get("collection", bound.get("array"))
        if type(values) not in (list, tuple, range):
            source = args[0] if args else kwargs.get("collection", kwargs.get("array"))
            _require(type(source) is dict and source.get("$kind") in ("generator", "iterator"))
            values = _decode(source["data"])
        _require(type(values) in (list, tuple, range) and all(type(v) is int for v in values))
    if bound.get("iteratee") is _CALLBACKS["square"]:
        values = bound.get("collection", bound.get("obj"))
        _require(type(values) in (list, tuple, range, dict))
        _require(all(_number(v) for v in (values.values() if type(values) is dict else values)))
    if any(isinstance(v, _Partial) for v in bound.values()):
        _require(name == "map_" and type(bound["collection"]) in (list, tuple, range))
        _require(all(_number(v) for v in bound["collection"]))
    for cb in bound.values():
        if type(cb) is _Item:
            source = bound.get("collection", bound.get("array", bound.get("obj")))
            _require(type(source) in (list, tuple, dict))
            for item in source.values() if type(source) is dict else source:
                if cb.mode == "get":
                    _require(type(item) is dict)
                else:
                    _require(type(item) in (dict, list, tuple, str))
    if name in ("zip_with", "unzip_with") and bound.get("iteratee") is not None:
        rows = positional if name == "zip_with" else bound["array"]
        _require(all(_number(v) or type(v) is str for row in rows for v in row))
    # Each instrumented operation requires its own observation. A forged
    # receipt cannot omit the mode and request an uninstrumented call.
    if name == "random":
        _require(len(positional) == 1 and spec.get("observe") == "bounds")
    elif name == "retry":
        _require(not positional and spec.get("observe") == "attempts")
    elif name == "chunk" and bound.get("size", 0) > 1024:
        _require(len(bound["array"]) <= 128 and spec.get("observe") == "chunk_outcome")
    elif "observe" in spec:
        mode = spec["observe"]
        if mode == "array":
            _require(name in ("pull_all_by", "pull_all_with"))
        elif mode == "mapping":
            _require(name in ("get", "has") and type(bound["obj"]) is defaultdict)
        elif type(mode) is dict and set(mode) == {"shared_key"}:
            _require(name in ("merge", "defaults", "defaults_deep") and len(positional) == 2)
            key = mode["shared_key"]
            _require(_field(key) and type(positional[0]) is dict)
            _require(type(positional[1].get(key)) in (dict, list))
        else:
            _require(name == "map_" and type(bound.get("iteratee")) is _Partial)
            _require(type(mode) is dict and set(mode) == {"direct"} and _number(mode["direct"]))
    return name, positional, named


def validate(spec: dict) -> None:
    _prepare(spec)


def _result(value, *, mapping=False):
    if type(value) is _Constant:
        return {"$kind": "constant", "value": _result(value.value)}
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
    if type(value) in (dict, defaultdict):
        if any(type(k) is str and k.startswith(("$", "_")) for k in value):
            raise OverflowError("Unsupported result keys.")
        if mapping and any(type(k) is not str for k in value):
            if not all(type(k) in (str, bool, int, float, type(None)) for k in value):
                raise OverflowError("Unsupported result keys.")
            return {"$kind": "mapping", "data": [[_result(k), _result(v)] for k, v in value.items()]}
        if not all(type(k) is str for k in value):
            raise OverflowError("Unsupported result keys.")
        return {k: _result(v) for k, v in value.items()}
    if type(value) is list:
        return [_result(v) for v in value]
    if type(value) not in (str, int, float, bool, type(None)):
        raise OverflowError("Unsupported pydash result.")
    return value


def _observed(function, *args, **kwargs):
    """Preserve a direct call and its mapped counterpart as separate outcomes."""
    try:
        return {"value": function(*args, **kwargs)}
    except (TypeError, ValueError, LookupError, AttributeError) as exc:
        return {"exception": type(exc).__name__}


def _merge_adapter(package):
    difference = getattr(package, "difference", None)
    if not callable(difference):
        raise Unavailable("The array comparison helper is unavailable.")

    def merge_lists(left, right):
        if type(left) is list and type(right) is list:
            return difference(left + right)
        return None

    return merge_lists


def _bounds(package, operation, start):
    """The pinned wheels delegate to these two names. Never draw a sample."""
    utilities = getattr(package, "utilities", None)
    if utilities is None or getattr(utilities, "random", None) is not operation:
        raise Unavailable("Unknown sampling implementation.")
    randint, uniform = getattr(utilities, "randint", None), getattr(utilities, "uniform", None)
    if not callable(randint) or not callable(uniform):
        raise Unavailable("The two sampler hooks are unavailable.")
    calls = []

    def record(sampler, lower, upper):
        calls.append({"sampler": sampler, "lower": lower, "upper": upper})
        return lower

    # The release worker runs one spec at a time in a private process.
    try:
        utilities.randint = lambda a, b: record("randint", a, b)
        utilities.uniform = lambda a, b: record("uniform", a, b)
        operation(start)
    finally:
        utilities.randint, utilities.uniform = randint, uniform
    if len(calls) != 1:
        raise Unavailable("Expected exactly one request for a sample.")
    return calls[0]


def _attempts(operation, attempts, delay, on_exception):
    """Observe only the callback attempts from one bounded, zero-delay retry."""
    failure = ValueError()
    count = 0

    def fail():
        nonlocal count
        # Stop triggering retries even if a release exceeds its stated cap.
        if count >= attempts:
            return None
        count += 1
        raise failure

    retry = operation(attempts=attempts, delay=delay, on_exception=on_exception)
    try:
        retry(fail)()
    except ValueError as exc:
        if exc is not failure:
            raise
        if count == attempts:
            return on_exception.calls
    raise Unavailable("The fixed failures did not reach the expected retry count.")


def measure(spec: dict):
    """Invoke one validated public API with fresh copies of all mutable inputs."""
    name, args, kwargs = _prepare(spec)
    import pydash

    # Only a package call can produce an observed exception. Lookup and encoding
    # failures must surface as a harness error even if they raise ValueError.
    operation = getattr(pydash, name, None)
    if not callable(operation):
        raise Unavailable("The selected pydash operation is unavailable.")
    args = [v.bind(pydash) if isinstance(v, _Partial) else v for v in args]
    kwargs = {k: v.bind(pydash) if isinstance(v, _Partial) else v for k, v in kwargs.items()}
    if name == "merge_with":
        customizer = _merge_adapter(pydash)
        if "iteratee" in kwargs:
            kwargs["iteratee"] = customizer
        else:
            args[2] = customizer
    mode = spec.get("observe")
    if mode == "bounds":
        observed = _bounds(pydash, operation, args[0])
    elif mode == "attempts":
        observed = _attempts(operation, **kwargs)
    elif mode == "chunk_outcome":
        # Some releases cast the integer size to float. Only the actual
        # package call may yield an observed overflow. Encoding and harness
        # limits must still fail outside this block.
        try:
            observed = {"chunks": operation(*args, **kwargs)}
        except OverflowError:
            observed = {"exception": "OverflowError"}
    elif name == "conforms":
        predicate = operation(args[0])
        if not callable(predicate):
            raise Unavailable("The predicate adapter is unavailable.")
        observed = predicate(args[1])
    elif type(mode) is dict and "shared_key" in mode:
        result = operation(*args)
        key = mode["shared_key"]
        # Compare identities only. The worker never writes to the result and
        # never interprets a report-supplied expression as a path.
        if (
            type(result) is not dict
            or type(result.get(key)) not in (dict, list)
            or type(args[1].get(key)) not in (dict, list)
        ):
            raise Unavailable("The nested containers cannot be compared on this release.")
        observed = result[key] is args[1][key]
    elif type(mode) is dict:
        direct = _observed(kwargs.get("iteratee") if len(args) < 2 else args[1], mode["direct"])
        observed = {"direct": direct, "mapped": _observed(operation, *args, **kwargs)}
    else:
        observed = operation(*args, **kwargs)
    try:
        if mode == "array":
            result = _result(args[0] if args else kwargs["array"])
        elif mode == "mapping":
            obj = args[0] if args else kwargs["obj"]
            result = {"returned": _result(observed), "after": _result(obj, mapping=True)}
        else:
            result = _result(
                observed,
                mapping=name
                in (
                    "to_dict",
                    "count_by",
                    "group_by",
                    "key_by",
                    "invert",
                    "invert_by",
                    "pick",
                    "pick_by",
                    "omit",
                    "omit_by",
                ),
            )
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

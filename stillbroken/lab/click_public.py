"""Fixed public Click operations. A report can supply data, never executable objects."""

from __future__ import annotations

import inspect
import io
import json
import warnings

from . import click_api
from .click_schema import SCALARS, _build_type
from .literals import validate_value
from .unavailable import Unavailable


# Constructors admit only the following data fields. In particular, no context,
# callback, converter, stream or file handle can be supplied by the caller.
_ERRORS = {
    "ClickException": ("message",),
    "UsageError": ("message", "ctx"),
    "BadArgumentUsage": ("message", "ctx"),
    "BadOptionUsage": ("option_name", "message", "ctx"),
    "BadParameter": ("message", "ctx", "param", "param_hint"),
    "MissingParameter": ("message", "ctx", "param", "param_hint", "param_type"),
    "NoSuchOption": ("option_name", "message", "possibilities", "ctx"),
}
_FORMATS = {
    "%Y-%m-%d",
    "%Y%m%d",
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%dT%H:%M:%S%z",
    "%d/%m/%Y",
    "%m/%d/%Y",
    "%H:%M:%S",
    "%H:%M",
}
_PARAMS = {
    "DateTime": ("formats",),
    "Choice": ("choices", "case_sensitive"),
    "IntRange": ("min", "max", "clamp", "min_open", "max_open"),
    "FloatRange": ("min", "max", "clamp", "min_open", "max_open"),
    "Path": (
        "exists",
        "file_okay",
        "dir_okay",
        "writable",
        "readable",
        "resolve_path",
        "allow_dash",
        "executable",
    ),
    "Context": ("command_name",),
}
_ATTRIBUTES = {
    **{n: {"name"} for n in SCALARS},
    "DateTime": {"name", "formats"},
    "Choice": {"choices", "case_sensitive", "name"},
    "IntRange": {"name", "min", "max", "min_open", "max_open", "clamp"},
    "FloatRange": {"name", "min", "max", "min_open", "max_open", "clamp"},
    "Path": {
        "path_type",
        "name",
        "exists",
        "file_okay",
        "dir_okay",
        "writable",
        "readable",
        "resolve_path",
        "allow_dash",
        "executable",
    },
    "Context": {
        "args",
        "params",
        "protected_args",
        "allow_extra_args",
        "allow_interspersed_args",
        "ignore_unknown_options",
        "show_default",
        "color",
        "info_name",
        "invoked_subcommand",
        "resilient_parsing",
    },
}
_ERROR_ATTRIBUTES = {
    "message",
    "exit_code",
    "args",
    "option_name",
    "param_hint",
    "param_type",
    "possibilities",
}
_TYPE_METHODS = {"convert", "call", "get_metavar", "get_missing_message", "to_info_dict"}
_METHOD_FIELDS = {
    "convert": ("value", "param", "ctx"),
    "call": ("value", "param", "ctx"),
    "get_metavar": ("param", "ctx"),
    "get_missing_message": ("param", "ctx"),
    "to_info_dict": (),
}
_FUNCTIONS = {
    "echo",
    "secho",
    "style",
    "unstyle",
    "confirm",
    "prompt",
    "progressbar",
    "wrap_text",
    "argument",
    "option",
    "command",
    "group",
}
_CLASSES = (
    _PARAMS.keys()
    | _ERRORS.keys()
    | {
        "Argument",
        "Command",
        "CommandCollection",
        "DateTime",
        "File",
        "FileError",
        "Group",
        "HelpFormatter",
        "Option",
        "Parameter",
        "ParamType",
        "Tuple",
    }
)
_NAMESPACES = {
    "": _CLASSES | _FUNCTIONS | SCALARS,
    "types": (_PARAMS.keys() - {"Context"}) | {"Tuple", "File", "ParamType"} | SCALARS,
    "core": {"Argument", "Command", "CommandCollection", "Context", "Group", "Option", "Parameter"},
    "exceptions": _ERRORS.keys() | {"FileError"},
    "testing": {"CliRunner", "Result"},
    "termui": {"secho", "style", "unstyle", "confirm", "prompt", "progressbar"},
    "utils": {"echo"},
}
PUBLIC = frozenset(
    (module + "." if module else "") + name for module, symbols in _NAMESPACES.items() for name in symbols
)
_SIGNATURE_METHODS = {
    "Context": {"call_on_close", "invoke", "forward", "with_resource", "get_parameter_source", "get_help"},
    "Group": {"command", "group", "add_command", "get_command"},
    "Command": {"main", "invoke", "get_help", "parse_args", "make_context"},
    "CliRunner": {"invoke", "isolation"},
    "ClickException": {"show", "format_message"},
}
for _name in ("Choice", "IntRange", "FloatRange", "Path", "ParamType", "Tuple", "DateTime", "File"):
    _SIGNATURE_METHODS[_name] = _TYPE_METHODS - {"call"}


def _require(ok):
    if not ok:
        raise ValueError("Use a supported, literal Click API observation.")


def _string(value, limit=200):
    return type(value) is str and len(value) <= limit and "\0" not in value


def _simple(value):
    return value is None or type(value) in (bool, int, float) or _string(value)


def _fields(args, kwargs, names):
    _require(type(args) is list and len(args) <= len(names))
    _require(type(kwargs) is dict and kwargs.keys() <= set(names[len(args) :]))
    return {**dict(zip(names, args)), **kwargs}


def _constructor(name, args, kwargs):
    if name in SCALARS:
        _require(args == [] and kwargs == {})
        return
    if name in _ERRORS:
        fields = _fields(args, kwargs, _ERRORS[name])
        for key, value in fields.items():
            if key in {"ctx", "param"}:
                _require(value is None)
            elif key in {"param_hint", "possibilities"} and type(value) is list:
                _require(len(value) <= 12 and all(_string(v, 48) for v in value))
            else:
                _require(value is None or _string(value))
        return
    _require(name in _PARAMS)
    fields = _fields(args, kwargs, _PARAMS[name])
    if name == "Context":
        _require(len(args) == 1 and not kwargs and (args[0] is None or _string(args[0], 64)))
    elif name == "DateTime":
        formats = fields.get("formats")
        _require(
            formats is None
            or type(formats) is list
            and 1 <= len(formats) <= 6
            and all(type(v) is str and v in _FORMATS for v in formats)
        )
    elif name == "Path":
        # A Path may be inspected after construction only. Calling or
        # converting it would consult the host filesystem.
        _require(not args and all(type(v) is bool for v in fields.values()))
    elif name == "Choice":
        choices = fields.get("choices")
        _require(type(choices) is list and len(choices) <= 20 and all(_simple(v) for v in choices))
        _require(type(fields.get("case_sensitive", True)) is bool)
    else:
        _require(len(args) <= 2)
        for key, value in fields.items():
            if key in {"min", "max"}:
                _require(value is None or type(value) in (int, float))
            else:
                _require(type(value) is bool)


def _outputs(spec):
    _require(set(spec) == {"action", "function", "contexts", "calls"})
    colors, calls = spec["contexts"], spec["calls"]
    _require(
        type(colors) is list and len(colors) <= 3 and all(v is None or type(v) is bool for v in colors)
    )
    _require(len(set(colors)) == len(colors))
    _require(type(calls) is list and 1 <= len(calls) <= 10)
    length = 0
    for call in calls:
        _require(type(call) is dict)
        binary = "bytes_hex" in call
        key = "bytes_hex" if binary else "text"
        _require(set(call) == {"kind", key, "style", "options"})
        method = call["kind"]
        _require(method in ("echo", "secho", "print"))
        if binary:
            encoded = call[key]
            _require(not colors and (method == "secho" or method == "echo" and call["style"] is None))
            _require(
                _string(encoded, 192)
                and len(encoded) % 2 == 0
                and all(c in "0123456789abcdef" for c in encoded)
            )
        else:
            _require(_string(call[key], 144))
        length += len(call[key])
        opts = call["options"]
        _require(type(opts) is dict and opts.keys() <= {"err", "nl", "color"})
        _require(all(type(v) is bool or k == "color" and v is None for k, v in opts.items()))
        _require(method != "print" or not opts)
        if call["style"] is None:
            _require(method == "echo")
        else:
            _require(type(call["style"]) is dict)
            flags = dict(call["style"])
            for color in ("fg", "bg"):
                rgb = flags.get(color)
                if type(rgb) is list:
                    _require(
                        len(rgb) == 3
                        and all(type(channel) is int and 0 <= channel <= 255 for channel in rgb)
                    )
                    del flags[color]
            click_api.validate(
                {
                    "action": "api",
                    "function": "style",
                    "value": call.get("text", ""),
                    "options": flags,
                }
            )
    _require(length <= 420)


def _progress_input(spec):
    _require(set(spec) == {"action", "function", "length", "options", "updates"})
    _require(type(spec["length"]) is int and 1 <= spec["length"] <= 1024)
    opts = spec["options"]
    _require(
        type(opts) is dict
        and opts.keys()
        <= {"label", "width", "show_eta", "show_pos", "show_percent", "update_min_steps", "hidden"}
    )
    for key, value in opts.items():
        if key == "label":
            _require(_string(value, 72) and value.isprintable())
        elif key in ("width", "update_min_steps"):
            # A zero width asks Click to query a host terminal.
            _require(type(value) is int and 1 <= value <= 100)
        else:
            _require(type(value) is bool)
    steps = spec["updates"]
    _require(
        type(steps) is list
        and len(steps) <= 16
        and all(n is None or type(n) is int and 0 <= n <= 128 for n in steps)
    )


def validate(spec: dict) -> None:
    _require(type(spec) is dict and spec.get("action") == "public_api")
    validate_value(spec)
    _require(len(json.dumps(spec, ensure_ascii=False, separators=(",", ":")).encode()) <= 4096)
    operation = spec.get("function")
    if operation == "progress":
        _progress_input(spec)
        return
    if operation == "output":
        _outputs(spec)
        return
    symbol = spec.get("symbol")
    _require(type(symbol) is str and symbol in PUBLIC and type(operation) is str)
    name = symbol.rpartition(".")[2]
    extra = set(spec) - {"action", "function", "symbol"}
    if operation == "signature":
        _require(
            not extra
            or extra == {"method"}
            and type(spec["method"]) is str
            and spec["method"] in _SIGNATURE_METHODS.get(name, ())
        )
        return
    _require({"args", "kwargs"} <= extra)
    _constructor(name, spec["args"], spec["kwargs"])
    extra -= {"args", "kwargs"}
    if operation == "constructor":
        _require(not extra and name in (_PARAMS.keys() | _ERRORS.keys()) - {"Context"})
    elif operation == "member":
        _require(extra == {"attribute"} and type(spec["attribute"]) is str)
        _require(spec["attribute"] in (_ERROR_ATTRIBUTES if name in _ERRORS else _ATTRIBUTES[name]))
    elif operation == "exception":
        _require(name in _ERRORS and extra == {"display"})
        _require(spec["display"] in ("str", "print", "repr", "format_message", "show"))
    elif operation == "type_method":
        _require(
            name in {"Choice", "IntRange", "FloatRange", "DateTime"} | SCALARS
            and extra == {"method", "arguments", "named"}
        )
        method = spec["method"]
        _require(type(method) is str and method in _TYPE_METHODS)
        fields = _fields(spec["arguments"], spec["named"], _METHOD_FIELDS[method])
        if method in ("call", "convert"):
            _require("value" in fields and _simple(fields["value"]))
        _require(fields.get("param") is None)
        context = fields.get("ctx")
        if context is not None:
            _require(
                type(context) is dict and set(context) == {"command"} and _string(context["command"], 64)
            )
    else:
        raise ValueError("Unsupported public Click operation.")


def _require_symbol(click, symbol):
    from click import core, exceptions, termui, testing, types, utils

    modules = {
        "": click,
        "core": core,
        "exceptions": exceptions,
        "termui": termui,
        "testing": testing,
        "types": types,
        "utils": utils,
    }
    namespace, _, name = symbol.rpartition(".")
    owner = modules[namespace]
    if not hasattr(owner, name):
        raise Unavailable("Missing Click symbol.")
    return owner, name


def _signature(owner, name, method):
    # Only inspect names selected from the fixed signature registry. Objects
    # retrieved by this branch never become callable instructions.
    target = getattr(owner, name)
    if method:
        if not hasattr(target, method):
            raise Unavailable("Missing Click method.")
        target = getattr(target, method)
    try:
        fields = inspect.signature(target).parameters
    except (ValueError, TypeError) as error:
        raise Unavailable("No public signature on this release.") from error
    required = []
    parameters = []
    variadic = []
    defaults = {}
    keyword_only = []
    positional_only = []
    for label, p in fields.items():
        if label in {"cls", "self"}:
            continue
        if p.kind in (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD):
            variadic.append(("*" if p.kind == inspect.Parameter.VAR_POSITIONAL else "**") + label)
        else:
            parameters.append(label)
            if p.kind == inspect.Parameter.KEYWORD_ONLY:
                keyword_only.append(label)
            elif p.kind == inspect.Parameter.POSITIONAL_ONLY:
                positional_only.append(label)
            if p.default is inspect.Parameter.empty:
                required.append(label)
            elif _simple(p.default):
                defaults[label] = p.default
    return {
        "parameters": parameters,
        "required": required,
        "variadic": variadic,
        "keyword_only": keyword_only,
        "positional_only": positional_only,
        "literal_defaults": defaults,
    }


def _make(click, name, args, kwargs):
    from click import exceptions

    # Keep calls static. No entry points, module paths, class names or hooks
    # can be injected by supplying an alternative string in a receipt.
    if name in SCALARS:
        return _build_type(click, name)
    if name == "DateTime":
        return click.DateTime(*args, **kwargs)
    if name == "Context":
        return click.Context(click.Command(args[0]))
    if name == "Choice":
        return click.Choice(*args, **kwargs)
    if name == "IntRange":
        return click.IntRange(*args, **kwargs)
    if name == "FloatRange":
        return click.FloatRange(*args, **kwargs)
    if name == "Path":
        return click.Path(**kwargs)
    if name == "ClickException":
        return exceptions.ClickException(*args, **kwargs)
    if name == "UsageError":
        return exceptions.UsageError(*args, **kwargs)
    if name == "BadArgumentUsage":
        return exceptions.BadArgumentUsage(*args, **kwargs)
    if name == "BadOptionUsage":
        return exceptions.BadOptionUsage(*args, **kwargs)
    if name == "BadParameter":
        return exceptions.BadParameter(*args, **kwargs)
    if name == "MissingParameter":
        return exceptions.MissingParameter(*args, **kwargs)
    if name == "NoSuchOption":
        return exceptions.NoSuchOption(*args, **kwargs)
    raise ValueError("Unsupported Click constructor.")


def _exception(error, display):
    if display == "str":
        return {"text": str(error)}
    if display == "repr":
        return {"text": repr(error)}
    if display == "format_message":
        if not hasattr(error, "format_message"):
            raise Unavailable("Missing Click exception formatter.")
        return {"text": error.format_message()}
    with click_api._streams() as (out, err):
        if display == "print":
            print(error)
        else:
            error.show()
        return {"stdout": click_api._content(out), "stderr": click_api._content(err)}


def _type_method(click, instance, method, args, named):
    def materialize(field):
        if type(field) is dict:
            return click.Context(click.Command(field["command"]))
        return field

    args = [materialize(arg) for arg in args]
    named = {key: materialize(value) for key, value in named.items()}
    if method != "call" and not hasattr(instance, method):
        raise Unavailable("Missing Click type method.")
    if method == "get_metavar":
        return {"text": instance.get_metavar(*args, **named)}
    if method == "get_missing_message":
        return {"text": instance.get_missing_message(*args, **named)}
    if method == "to_info_dict":
        return instance.to_info_dict()
    result = instance.convert(*args, **named) if method == "convert" else instance(*args, **named)
    return {"type": type(result).__name__, "value": repr(result)}


def _output(click, calls):
    with click_api._streams() as (out, err):
        for call in calls:
            options, style = call["options"], call["style"]
            if style:
                style = {k: tuple(v) if type(v) is list else v for k, v in style.items()}
            message = bytes.fromhex(call["bytes_hex"]) if "bytes_hex" in call else call["text"]
            if call["kind"] == "secho":
                click.secho(message, **style, **options)
            else:
                if style is not None:
                    message = click.style(message, **style)
                if call["kind"] == "print":
                    print(message)
                else:
                    click.echo(message, **options)
        if any("bytes_hex" in call for call in calls):
            return {"stdout_hex": out.buffer.getvalue().hex(), "stderr_hex": err.buffer.getvalue().hex()}
        return {"stdout": click_api._content(out), "stderr": click_api._content(err)}


def _context_outputs(click, spec):
    if not spec["contexts"]:
        return _output(click, spec["calls"])
    observations = []
    for color in spec["contexts"]:
        with click.Context(click.Command(None)) as ctx:
            if not hasattr(ctx, "color"):
                raise Unavailable("Missing Click context color setting.")
            ctx.color = color
            observations.append({"color": color, **_output(click, spec["calls"])})
    return {"contexts": observations}


def _progress(click, spec):
    # Rendering is confined to memory. Observe only entry output and position
    # counters. Never compare elapsed times, ETAs or transient update frames.
    class Display(io.StringIO):
        def isatty(self):
            return True

    with Display() as out:
        with click.progressbar(length=spec["length"], file=out, **spec["options"]) as bar:
            if not hasattr(bar, "pos") or spec["updates"] and not hasattr(bar, "update"):
                raise Unavailable("Missing a Click progress counter API.")
            entry = out.getvalue()
            positions = [bar.pos]
            for step in spec["updates"]:
                if step is None:
                    bar.update()
                else:
                    bar.update(step)
                positions.append(bar.pos)
        return {"output_on_entry": entry, "positions": positions, "position_on_exit": bar.pos}


def measure(spec: dict):
    validate(spec)
    import click

    operation = spec["function"]
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        if operation == "progress":
            return _progress(click, spec)
        if operation == "output":
            return _context_outputs(click, spec)
        owner, name = _require_symbol(click, spec["symbol"])
        if operation == "signature":
            return _signature(owner, name, spec.get("method"))
        instance = _make(click, name, spec["args"], spec["kwargs"])
        if operation == "exception":
            return _exception(instance, spec["display"])
        if operation == "type_method":
            return _type_method(click, instance, spec["method"], spec["arguments"], spec["named"])
        if operation == "member":
            attr = spec["attribute"]
            if not hasattr(instance, attr):
                return {"present": False}
            value = getattr(instance, attr)
            validate_value(value)
            return {"present": True, "value": value}
        result = {"constructed": True, "type": type(instance).__name__}
        if name == "Choice":
            result["choices"] = list(instance.choices)
        return result


def infer(text: str) -> list[dict]:
    from .click_public_read import candidates

    if type(text) is not str or not 1 <= len(text) <= 32_000 or "\0" in text:
        return []
    proposals = {}
    for case in candidates(text):
        try:
            validate(case["spec"])
        except (ValueError, TypeError, OverflowError, RecursionError):
            continue
        evidence = case["evidence"]
        if (
            not evidence
            or any(not row.strip() or row not in text for row in evidence)
            or sum(map(len, evidence)) > 1536
        ):
            continue
        # JSON distinguishes booleans, integers, and floats that compare
        # equal in Python. Conflicting assertions never choose a winner.
        key = json.dumps(case["spec"], sort_keys=True)
        if key in proposals:
            prior = proposals[key]
            if (
                "expected" in prior
                and "expected" in case
                and json.dumps(prior["expected"]["value"]) != json.dumps(case["expected"]["value"])
            ):
                prior.pop("expected")
        elif len(proposals) < 4:
            proposals[key] = case
    return list(proposals.values())

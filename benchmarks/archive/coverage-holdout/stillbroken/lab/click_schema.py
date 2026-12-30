"""Closed set of Click operations with worker-side validation.

No dotted-name resolution, file or path types, callback expressions, metadata
discovery, or user-controlled system environment variable names.
"""

from __future__ import annotations

import io
import json
import math
import re


def _require(ok):
    if not ok:
        raise ValueError("Unsupported Click example.")


def _mapping(value, keys, *, exact=False):
    _require(type(value) is dict and len(value) <= len(keys) and value.keys() <= keys)
    _require(not exact or len(value) == len(keys))


def _list(value, limit, minimum=0):
    _require(type(value) is list and minimum <= len(value) <= limit)
    return value


def _text(value, size=160, *, lines=False):
    _require(type(value) is str and len(value) <= size)
    _require(all(c.isprintable() or (lines and c in "\n\t") for c in value))


def _matches(value, pattern):
    _text(value, 72)
    _require(re.fullmatch(pattern, value, re.ASCII))


def _number(value):
    _require(type(value) in (int, float) and abs(value) <= 10**12 and math.isfinite(value))


def _literal(value, depth=0):
    if type(value) is str:
        _text(value)
    elif type(value) is list:
        _require(depth < 2)
        for child in _list(value, 12):
            _literal(child, depth + 1)
    elif type(value) is dict:
        _mapping(value, {"tuple"}, exact=True)
        _require(type(value["tuple"]) is list)
        _literal(value["tuple"], depth)
    elif value is not None and type(value) is not bool:
        _number(value)


SCALARS = {"STRING", "BOOL", "INT", "FLOAT", "UNPROCESSED", "UUID"}
BUILTINS = {"str", "int", "float", "bool"}
RANGES = {"IntRange", "FloatRange"}
_NAME = r"[A-Za-z0-9][A-Za-z0-9_.-]*"
_ENV = r"[A-Za-z][A-Za-z0-9_]*"
_FLAG = r"(?:--?|\+|/)[A-Za-z0-9_][A-Za-z0-9_-]*"


def _type(value, nested=False):
    if type(value) is str:
        _require(value in SCALARS | BUILTINS)
        return
    _require(type(value) is dict and type(value.get("kind")) is str)
    kind = value["kind"]
    if kind == "Choice":
        _mapping(value, {"kind", "choices", "case_sensitive"}, exact=True)
        _require(type(value["case_sensitive"]) is bool)
        for item in _list(value["choices"], 16):
            _require(type(item) in (str, int, bool, float))
            _literal(item)
    elif kind in RANGES:
        _mapping(value, {"kind", "min", "max", "clamp", "min_open", "max_open"})
        for name in ("min", "max"):
            if value.get(name) is not None:
                _number(value[name])
        for name in ("min_open", "max_open", "clamp"):
            _require(type(value.get(name, False)) is bool)
    else:
        _require(kind == "Tuple" and not nested)
        _mapping(value, {"kind", "types"}, exact=True)
        for item in _list(value["types"], 6, 1):
            _type(item, nested=True)


_PARAM = {"required", "is_eager", "expose_value", "multiple"}
_OPTION = {
    "is_flag",
    "count",
    "allow_from_autoenv",
    "show_choices",
    "show_envvar",
    "hidden",
    "prompt_required",
}
_CONTEXT = {"allow_extra_args", "allow_interspersed_args", "ignore_unknown_options", "show_default"}


def _context(settings, *, invocation=False):
    _require(type(settings) is dict and len(settings) <= 14)
    for key, val in settings.items():
        if key in _CONTEXT or (invocation and key == "standalone_mode"):
            _require(type(val) is bool)
        elif key == "auto_envvar_prefix":
            _matches(val, _ENV)
        elif key == "default_map":
            _require(type(val) is dict and len(val) <= 10)
            for name, default in val.items():
                _matches(name, _NAME)
                _literal(default)
        elif key in {"terminal_width", "max_content_width"}:
            _require(type(val) is int and 32 <= val <= 160)
        elif key == "help_option_names":
            for flag in _list(val, 4):
                _matches(flag, _FLAG)
        elif invocation and key == "env":
            _require(type(val) is dict and len(val) <= 8)
            for name, entry in val.items():
                _matches(name, _ENV)
                if entry is not None:
                    _text(entry, 256)
        elif invocation and key == "input":
            _text(val, 256, lines=True)
            _require(val.count("\n") <= 12)
        elif invocation and key == "prog_name":
            _matches(val, _NAME)
        else:
            raise ValueError("Unsupported Click context.")


def _parameter(param):
    _mapping(param, {"kind", "decls", "attrs"}, exact=True)
    _require(param["kind"] in ("option", "argument") and type(param["attrs"]) is dict)
    option = param["kind"] == "option"
    for decl in _list(param["decls"], 6 if option else 1, 1):
        _matches(decl, rf"(?:{_NAME}|{_FLAG}(?:[/;]{_FLAG})?)" if option else _NAME)
    for key, val in param["attrs"].items():
        if key in _PARAM or (option and key in _OPTION):
            _require(type(val) is bool)
        elif key == "type":
            _type(val)
        elif key == "nargs":
            _require(type(val) is int and (1 <= val <= 8 or (not option and val == -1)))
        elif key == "default" or (option and key == "flag_value"):
            _literal(val)
        elif key == "envvar":
            for name in _list(val if type(val) is list else [val], 4, 1):
                _matches(name, _ENV)
        elif key == "metavar" or (option and key == "help"):
            _text(val, 320, lines=True)
        elif option and key in ("prompt", "confirmation_prompt", "show_default", "deprecated"):
            if type(val) is not bool:
                _text(val)
        else:
            raise ValueError("Unsupported Click parameter.")


def _command(command, *, child=False):
    _mapping(command, {"name", "params", "attrs", "echo", "commands", "sources"})
    _require({"name", "params", "attrs"} <= command.keys() and type(command["attrs"]) is dict)
    _require(type(command.get("sources", False)) is bool)
    _matches(command["name"], _NAME)
    if "commands" in command:
        _require(not child)
        for item in _list(command["commands"], 4):
            _command(item, child=True)
    for param in _list(command["params"], 10):
        _parameter(param)
    for key, val in command["attrs"].items():
        if key == "context_settings":
            _context(val)
        elif key in ("help", "short_help", "epilog", "options_metavar"):
            _text(val, 480, lines=True)
        elif key in ("add_help_option", "no_args_is_help", "hidden"):
            _require(type(val) is bool)
        elif key == "deprecated":
            if type(val) is not bool:
                _text(val)
        elif "commands" in command and key in {"chain", "invoke_without_command"}:
            _require(type(val) is bool)
        else:
            raise ValueError("Unsupported Click command.")
    for line in _list(command.get("echo", []), 4):
        _mapping(line, {"message", "err", "nl"}, exact=True)
        _text(line["message"], lines=True)
        _require(type(line["err"]) is bool and type(line["nl"]) is bool)


def validate(spec: dict) -> None:
    """Check the entire schema again on the isolated side of the boundary."""
    _require(type(spec) is dict and type(spec.get("action")) is str)
    if spec["action"] in ("convert", "call"):
        _mapping(spec, {"action", "type", "value"}, exact=True)
        _type(spec["type"])
        _require(type(spec["type"]) is not str or spec["type"] in SCALARS)
        _literal(spec["value"])
    elif spec["action"] == "count":
        _mapping(spec, {"action", "converter", "param"}, exact=True)
        _require(spec["converter"] in ("ParamType", "function"))
        _parameter(spec["param"])
        attrs = spec["param"]["attrs"]
        _require(spec["param"]["kind"] == "option" and "default" in attrs)
        _require(attrs.keys() <= {"default", "help", "show_default", "required", "metavar"})
        _require(type(attrs["default"]) in (int, float, str, bool))
    elif spec["action"] == "reuse":
        _mapping(spec, {"action", "param"}, exact=True)
        _parameter(spec["param"])
        attrs = spec["param"]["attrs"]
        _require(spec["param"]["kind"] == "option" and type(attrs.get("default")) is list)
        _require(attrs.keys() <= {"default", "type", "help", "show_default"})
        _require(attrs.get("type", "UNPROCESSED") == "UNPROCESSED")
    else:
        _mapping(spec, {"action", "runner", "command", "argv", "invoke"})
        _require("runner" in spec)
        _mapping(spec["runner"], {"mix_stderr"})
        _require(type(spec["runner"].get("mix_stderr", False)) is bool)
        if spec["action"] in ("runner", "stderr"):
            _require(len(spec) == 2)
        else:
            _require(spec["action"] == "invoke" and len(spec) == 5)
            _command(spec["command"])
            for arg in _list(spec["argv"], 24):
                _text(arg, 256)
            _context(spec["invoke"], invocation=True)
    _require(len(json.dumps(spec, ensure_ascii=False, separators=(",", ":")).encode("utf-8")) <= 4096)


def _decode(value):
    if type(value) is list:
        return [_decode(item) for item in value]
    if type(value) is dict:
        return tuple(_decode(item) for item in value["tuple"])
    return value


def _build_type(click, value):
    if type(value) is str:
        return {
            "STRING": click.STRING,
            "INT": click.INT,
            "FLOAT": click.FLOAT,
            "BOOL": click.BOOL,
            "UNPROCESSED": click.UNPROCESSED,
            "UUID": click.UUID,
            "int": int,
            "float": float,
            "str": str,
            "bool": bool,
        }[value]
    kind = value["kind"]
    if kind == "Choice":
        return click.Choice(value["choices"], case_sensitive=value["case_sensitive"])
    if kind == "Tuple":
        return click.Tuple([_build_type(click, item) for item in value["types"]])
    factory = click.IntRange if kind == "IntRange" else click.FloatRange
    return factory(**{k: v for k, v in value.items() if k != "kind"})


# Even if a report says env={"PATH": ...}, the worker can only write this
# private namespace, and Click will not consult a worker's own PATH.
_PREFIX = "STILLBROKEN_EXAMPLE_"


class _PromptInput(io.BytesIO):
    """Stop a repeat prompt at EOF even in old CliRunner versions.

    Click 8.1's input wrapper treats every EOF as another empty reply. Stop
    there instead of allowing an unbounded loop. A final unterminated line
    needs one ordinary EOF so TextIOWrapper can return its buffered text.
    """

    def __init__(self, text):
        super().__init__(text.encode("utf-8"))
        self.partial = bool(text) and not text.endswith("\n")

    def read1(self, size=-1):
        chunk = super().read1(size)
        if size and not chunk:
            if not self.partial:
                raise EOFError
            self.partial = False
        return chunk


def _settings(settings):
    kwargs = settings.copy()
    if "auto_envvar_prefix" in kwargs:
        kwargs["auto_envvar_prefix"] = _PREFIX + kwargs["auto_envvar_prefix"]
    if "default_map" in kwargs:
        kwargs["default_map"] = {key: _decode(v) for key, v in kwargs["default_map"].items()}
    if "env" in kwargs:
        kwargs["env"] = {_PREFIX + key: v for key, v in kwargs["env"].items()}
    return kwargs


def _build_param(click, param, converter=None):
    attrs = param["attrs"].copy()
    if "type" in attrs:
        attrs["type"] = _build_type(click, attrs["type"])
    if converter is not None:
        attrs["type"] = converter
    for key in ("default", "flag_value"):
        if key in attrs:
            attrs[key] = _decode(attrs[key])
    if "envvar" in attrs:
        names = attrs["envvar"]
        attrs["envvar"] = _PREFIX + names if type(names) is str else [_PREFIX + name for name in names]
    factory = click.Option if param["kind"] == "option" else click.Argument
    return factory(param["decls"], **attrs)


def _display(params, command, inputs):
    text = repr(params)
    # Older Click releases sometimes stringify a missing-value sentinel.
    # Keep that symptom but omit the process-specific address. Never change
    # a literal that was present in the user's inputs.
    if any(p["attrs"].get("multiple") and "flag_value" in p["attrs"] for p in command["params"]):
        for marker in set(re.findall(r"<object object at 0x[0-9a-fA-F]{4,24}>", text)):
            if marker not in inputs:
                text = text.replace(marker, "<object object>")
    return text


def _build_command(click, command, calls, inputs):
    def capture(**params):
        # The sole callback is ours. No function, name or code from the report
        # is passed to Click. repr preserves tuple grouping and scalar types.
        ctx = click.get_current_context()
        values = _display(params, command, inputs)
        observed = {"command": ctx.info_name, "params": values}
        if values != repr(params):
            observed["object_addresses_removed"] = True
        if command.get("sources"):
            # 7.x predates the source API. This is only relevant if requested
            # by the example, otherwise it would create a spurious difference.
            if hasattr(ctx, "get_parameter_source"):
                sources = {}
                for key in params:
                    source = ctx.get_parameter_source(key)
                    sources[key] = source.name if source is not None else None
                observed["sources"] = sources
            else:
                observed["sources"] = None
        calls.append(observed)
        for line in command.get("echo", []):
            click.echo(**line)

    attrs = command["attrs"].copy()
    if "context_settings" in attrs:
        attrs["context_settings"] = _settings(attrs["context_settings"])
    params = [_build_param(click, item) for item in command["params"]]
    if "commands" in command:
        group = click.Group(command["name"], params=params, callback=capture, **attrs)
        for child in command["commands"]:
            group.add_command(_build_command(click, child, calls, inputs))
        return group
    return click.Command(command["name"], params=params, callback=capture, **attrs)


def _count_conversions(click, runner, spec):
    # An inert, type-changing stand-in measures only how often Click calls a
    # converter. Never load or implement the application's actual converter.
    inputs = []

    def count(value):
        inputs.append(type(value).__name__)
        return (value,)

    class Counter(click.ParamType):
        name = "counter"

        def convert(self, value, param, ctx):
            return count(value)

    converter = Counter() if spec["converter"] == "ParamType" else count
    param = _build_param(click, spec["param"], converter)
    result = runner.invoke(click.Command("example", params=[param]), [])
    return {"exit_code": result.exit_code, "conversions": len(inputs), "input_types": inputs}


def _check_reuse(click, runner, spec):
    # Keep both values alive and compare by identity. No mutation, memory
    # address, or application callback is needed to check for a shared list.
    seen = []

    def capture(**params):
        seen.extend(params.values())

    param = _build_param(click, spec["param"])
    cmd = click.Command("example", params=[param], callback=capture)
    codes = [runner.invoke(cmd, []).exit_code for _ in range(2)]
    both_lists = len(seen) == 2 and all(type(v) is list for v in seen)
    return {
        "exit_codes": codes,
        "types": [type(v).__name__ for v in seen],
        "same_list": seen[0] is seen[1] if both_lists else None,
    }


def measure(spec: dict):
    validate(spec)
    import click
    from click.testing import CliRunner

    action = spec["action"]
    if action in ("call", "convert"):
        kind = _build_type(click, spec["type"])
        value = _decode(spec["value"])
        result = kind(value) if action == "call" else kind.convert(value, None, None)
        return {"type": type(result).__name__, "value": repr(result)}
    if action == "count":
        return _count_conversions(click, CliRunner(), spec)
    if action == "reuse":
        return _check_reuse(click, CliRunner(), spec)
    runner = CliRunner(**spec["runner"])
    if action == "runner":
        return {"constructed": True}
    if action == "stderr":
        return {"stderr": runner.invoke(click.Command("example"), []).stderr}
    calls = []
    command = _build_command(click, spec["command"], calls, json.dumps(spec, ensure_ascii=False))
    settings = _settings(spec["invoke"])
    settings["input"] = _PromptInput(settings.get("input", ""))
    result = runner.invoke(command, list(spec["argv"]), **settings)
    observation = {"exit_code": result.exit_code, "calls": calls}
    if result.exception is not None:
        observation["exception"] = type(result.exception).__name__
    if result.output:
        observation["output"] = result.output
    if "echo" in spec["command"]:
        observation["stdout"] = result.stdout
        try:
            observation["stderr"] = result.stderr
        except ValueError:
            observation["stderr"] = None
    return observation


def control() -> bool:
    import click
    from click.testing import CliRunner

    seen = []
    command = click.Command(
        "example", params=[click.Option(["--n"], type=int)], callback=lambda n: seen.append(n)
    )
    result = CliRunner().invoke(command, ["--n", "3"])
    return result.exit_code == 0 and seen == [3]

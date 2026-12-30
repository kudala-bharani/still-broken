"""Closed set of Click operations with worker-side validation.

No dotted-name resolution, file or path types, callback expressions, metadata
discovery, or user-controlled system environment variable names.
"""

from __future__ import annotations

import enum
import io
import json
import math
import re
import warnings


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


def _help_text(value):
    # Click uses a paragraph consisting of a single backspace to preserve
    # manual wrapping. Keep that marker out of general data and terminal text.
    _require(type(value) is str and len(value) <= 480)
    for line in value.replace("\f", "\n").split("\n"):
        if line.strip(" \t") != "\b":
            _text(line, 480, lines=True)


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
_FLAG = r"(?:--?|\+|/)[A-Za-z0-9_][A-Za-z0-9_.-]*"


def _type(value, nested=False):
    if type(value) is str:
        _require(value in SCALARS | BUILTINS)
        return
    _require(type(value) is dict and type(value.get("kind")) is str)
    kind = value["kind"]
    if kind == "Choice":
        _mapping(value, {"kind", "choices", "case_sensitive"})
        _require("choices" in value and type(value.get("case_sensitive", True)) is bool)
        for item in _list(value["choices"], 16):
            _require(type(item) in (str, int, bool, float))
            _literal(item)
    elif kind == "StrEnum":
        _mapping(value, {"kind", "name", "members", "case_sensitive", "value_string"})
        if "value_string" in value:
            _require(value["value_string"] is True)
        _require({"name", "members"} <= value.keys())
        _matches(value["name"], r"[A-Z][A-Za-z0-9_]{0,39}")
        _require(type(value.get("case_sensitive", True)) is bool)
        names = set()
        for entry in _list(value["members"], 12, 1):
            key, text = _list(entry, 2, 2)
            _matches(key, r"[A-Z][A-Z0-9_]{0,35}")
            _require(key not in names)
            _text(text, 64)
            names.add(key)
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


def _defaults(mapping, depth=0):
    _require(type(mapping) is dict and len(mapping) <= 10 and depth <= 2)
    for name, value in mapping.items():
        _matches(name, _NAME)
        if type(value) is dict:
            _defaults(value, depth + 1)
        else:
            _literal(value)


def _context(settings, *, invocation=False):
    _require(type(settings) is dict and len(settings) <= 14)
    for key, val in settings.items():
        if key in _CONTEXT or (invocation and key in {"standalone_mode", "color"}):
            _require(type(val) is bool)
        elif key == "auto_envvar_prefix":
            _matches(val, _ENV)
        elif key == "default_map":
            _defaults(val)
        elif key in {"terminal_width", "max_content_width"}:
            _require(type(val) is int and 32 <= val <= 160)
        elif key == "help_option_names":
            for flag in _list(val, 4):
                if flag != "-?":
                    _matches(flag, _FLAG)
        elif invocation and key == "obj":
            _require(type(val) is dict and not val)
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
            _matches(val, r"[A-Za-z0-9_][A-Za-z0-9_.-]*")
        else:
            raise ValueError("Unsupported Click context.")


def _parameter(param):
    _mapping(param, {"kind", "decls", "attrs", "observe_name", "class_flag", "observe"})
    _require({"kind", "decls", "attrs"} <= param.keys())
    _require(param["kind"] in ("option", "argument") and type(param["attrs"]) is dict)
    option = param["kind"] == "option"
    if "observe" in param:
        _require(option and not {"class_flag", "observe_name"} & param.keys())
        watch = param["observe"]
        _mapping(watch, {"kind", "returns"}, exact=True)
        _require(
            watch["kind"] in ("value", "params", "subcommand") and watch["returns"] in ("value", "none")
        )
    if "class_flag" in param:
        _require(option and param["class_flag"] in ("first", "second"))
        _require(param["attrs"].keys() <= {"help", "default", "show_default", "is_flag"})
        _require(type(param["attrs"].get("default", False)) is bool)
        _require(param["attrs"].get("is_flag", True) is True)
    if "observe_name" in param:
        _require(option and param["observe_name"] is True and param["attrs"].get("expose_value") is False)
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
        elif option and key == "help":
            _help_text(val)
        elif key == "metavar":
            _text(val, 320, lines=True)
        elif option and key in ("prompt", "confirmation_prompt", "show_default", "deprecated"):
            if type(val) is not bool:
                _text(val)
        else:
            raise ValueError("Unsupported Click parameter.")


def destination(param):
    """Follow Click's documented spelling rules for simple destination names."""
    if not param["attrs"].get("expose_value", True):
        return None
    explicit = next((d for d in param["decls"] if d.isidentifier()), None)
    if explicit is not None and param["kind"] == "option":
        return explicit
    decl = next((d for d in param["decls"] if d.startswith("--")), param["decls"][0])
    return decl.lstrip("-+/").split("/", 1)[0].split(";", 1)[0].lower().replace("-", "_")


def _command(command, *, depth=0):
    _mapping(
        command,
        {
            "name",
            "params",
            "attrs",
            "echo",
            "commands",
            "sources",
            "dispatch",
            "default_child",
            "exception",
            "registered_as",
            "returns",
            "context_color",
            "show_settings",
        },
    )
    _require({"name", "params", "attrs"} <= command.keys() and type(command["attrs"]) is dict)
    _require(type(command.get("sources", False)) is bool)
    _matches(command["name"], _NAME)
    if "registered_as" in command:
        _require(depth > 0)
        _matches(command["registered_as"], _NAME)
    if "returns" in command:
        _matches(command["returns"], _ENV)
        _require(not {"dispatch", "exception", "commands"} & command.keys())
    if "context_color" in command:
        _require(command["context_color"] is True)
    if "show_settings" in command:
        _require(command["show_settings"] is True)
    if "commands" in command:
        _require(depth < 2)
        children = _list(command["commands"], 8)
        for item in children:
            _command(item, depth=depth + 1)
        labels = {c.get("registered_as", c["name"]): c for c in children}
        _require(len(labels) == len(children))
        if "default_child" in command:
            child = command["default_child"]
            _matches(child, _NAME)
            _require(command["attrs"].get("invoke_without_command") is True)
            _require(child in labels and not labels[child].keys() & {"commands", "dispatch"})
        # Each command has at most one outgoing edge. Walk to a terminal
        # sibling and reject any repeats, undeclared targets, or groups.
        for label, item in labels.items():
            seen = set()
            while "dispatch" in item:
                _require(label not in seen)
                seen.add(label)
                label = item["dispatch"]["target"]
                _require(label in labels and "commands" not in labels[label])
                item = labels[label]
    else:
        _require("default_child" not in command)
    if "dispatch" in command:
        _require(depth > 0 and "exception" not in command and "commands" not in command)
        dispatch = command["dispatch"]
        _mapping(dispatch, {"target", "kwargs", "forward"})
        _require({"target", "kwargs"} <= dispatch.keys())
        if "forward" in dispatch:
            _require(dispatch["forward"] is True and dispatch["kwargs"] == {})
        _matches(dispatch["target"], _NAME)
        _require(type(dispatch["kwargs"]) is dict and len(dispatch["kwargs"]) <= 8)
        for key, value in dispatch["kwargs"].items():
            _matches(key, _ENV)
            _literal(value)
    if "exception" in command:
        error = command["exception"]
        _mapping(error, {"message", "notes"}, exact=True)
        _text(error["message"])
        for note in _list(error["notes"], 4):
            _text(note)
    for param in _list(command["params"], 10):
        _parameter(param)
    if "returns" in command:
        _require(command["returns"] in {destination(p) for p in command["params"]})
    for key, val in command["attrs"].items():
        if key == "context_settings":
            _context(val)
        elif key == "options_metavar" and val is None:
            continue
        elif key in ("help", "short_help", "epilog", "options_metavar"):
            _help_text(val)
        elif "commands" in command and key == "subcommand_metavar":
            _text(val)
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
        _require(spec["param"].keys() == {"kind", "decls", "attrs"})
        attrs = spec["param"]["attrs"]
        _require(spec["param"]["kind"] == "option" and "default" in attrs)
        _require(attrs.keys() <= {"default", "help", "show_default", "required", "metavar"})
        _require(type(attrs["default"]) in (int, float, str, bool))
    elif spec["action"] == "reuse":
        _mapping(spec, {"action", "param"}, exact=True)
        _parameter(spec["param"])
        _require(spec["param"].keys() == {"kind", "decls", "attrs"})
        attrs = spec["param"]["attrs"]
        _require(spec["param"]["kind"] == "option" and type(attrs.get("default")) is list)
        _require(attrs.keys() <= {"default", "type", "help", "show_default"})
        _require(attrs.get("type", "UNPROCESSED") == "UNPROCESSED")
    elif spec["action"] == "parameter":
        _mapping(spec, {"action", "operation", "param", "command_name", "callback_key"})
        _require({"operation", "param"} <= spec.keys())
        param = spec["param"]
        _parameter(param)
        _require(param.keys() == {"kind", "decls", "attrs"})
        if spec["operation"] == "name":
            _require("command_name" not in spec)
            if "callback_key" in spec:
                _matches(spec["callback_key"], _ENV)
        else:
            _require(spec["operation"] in ("default", "process_default"))
            _require("command_name" in spec and "callback_key" not in spec)
            _matches(spec["command_name"], _NAME)
            _require(not {"prompt", "envvar"} & param["attrs"].keys())
            if spec["operation"] == "process_default":
                _require(param["attrs"].get("multiple") and param["attrs"].get("is_flag"))
            else:
                _require("default" in param["attrs"])
    elif spec["action"] == "main":
        _mapping(spec, {"action", "command", "standalone_mode", "callback_result", "prog_name"})
        _require("command" in spec and type(spec.get("standalone_mode", True)) is bool)
        cmd = spec["command"]
        _command(cmd)
        if "callback_result" in spec:
            _require(cmd.keys() == {"name", "attrs", "params", "commands"} and not cmd["commands"])
            _require(cmd["attrs"].get("invoke_without_command") is True)
            _require(type(spec["callback_result"]) in (int, float, bool, str))
            _literal(spec["callback_result"])
            _require("prog_name" in spec and spec.get("standalone_mode") is False)
            _matches(spec["prog_name"], r"[A-Za-z0-9_][A-Za-z0-9_.-]*")
        else:
            _require(cmd.keys() == {"name", "attrs", "params", "returns"} and "prog_name" not in spec)
        _require(not {"context_settings", "no_args_is_help"} & cmd["attrs"].keys())
        for param in cmd["params"]:
            _require(param["kind"] == "option" and param.keys() == {"kind", "decls", "attrs"})
            _require(
                "default" in param["attrs"]
                or "callback_result" in spec
                and not param["attrs"].get("required")
            )
            _require(not {"prompt", "envvar", "is_eager"} & param["attrs"].keys())
    elif spec["action"] == "help":
        _mapping(spec, {"action", "command", "prog_name"})
        _require("command" in spec)
        if "prog_name" in spec:
            _matches(spec["prog_name"], r"[A-Za-z0-9_][A-Za-z0-9_.-]*")
        _command(spec["command"])
    elif spec["action"] == "prompt":
        _mapping(spec, {"action", "param", "input"}, exact=True)
        _parameter(spec["param"])
        _require(spec["param"]["kind"] == "option" and spec["param"]["attrs"].get("prompt"))
        _require(spec["param"].keys() == {"kind", "decls", "attrs"})
        _context({"input": spec["input"]}, invocation=True)
    elif spec["action"] == "parse":
        _mapping(spec, {"action", "command", "argv"}, exact=True)
        command = spec["command"]
        _command(command)
        _require(command.keys() <= {"name", "commands", "params", "attrs"} and not command.get("commands"))
        _require(
            command["attrs"].keys()
            <= {"help", "short_help", "epilog", "options_metavar", "context_settings"}
        )
        _require(command["attrs"].get("context_settings", {}).keys() <= _CONTEXT)
        _require(command["params"])
        for param in command["params"]:
            _require(param.keys() == {"kind", "decls", "attrs"})
            _require(not {"prompt", "envvar", "is_eager"} & param["attrs"].keys())
        for arg in _list(spec["argv"], 24, 1):
            _text(arg, 256)
            _require(arg.partition("=")[0] != "--help")
    elif spec["action"] == "stderr":
        _mapping(spec, {"action", "runner", "exit_code"})
        _require("runner" in spec)
        _mapping(spec["runner"], {"mix_stderr"})
        _require(type(spec["runner"].get("mix_stderr", False)) is bool)
        code = spec.get("exit_code", 0)
        _require(type(code) is int and 0 <= code <= 99)
    else:
        _mapping(spec, {"action", "runner", "command", "argv", "invoke", "script"})
        _require("runner" in spec)
        _mapping(spec["runner"], {"mix_stderr", "env"})
        _require(type(spec["runner"].get("mix_stderr", False)) is bool)
        if "env" in spec["runner"]:
            _context({"env": spec["runner"]["env"]}, invocation=True)
        if spec["action"] == "runner":
            _require(len(spec) == 2)
        else:
            _require(spec["action"] == "invoke" and {"command", "argv", "invoke"} <= spec.keys())
            _command(spec["command"])
            for arg in _list(spec["argv"], 24):
                _text(arg, 256)
            _context(spec["invoke"], invocation=True)
            if "script" in spec:
                _require(spec["script"] is True and not spec["runner"] and "prog_name" in spec["invoke"])
    _require(len(json.dumps(spec, ensure_ascii=False, separators=(",", ":")).encode("utf-8")) <= 4096)


def _decode(value):
    if type(value) is list:
        return [_decode(item) for item in value]
    if type(value) is dict:
        return tuple(_decode(item) for item in value["tuple"])
    return value


def _build_type(click, value):
    if type(value) is str:
        # UNPROCESSED was added in 4.0. Never look it up on a release
        # that only needs one of the older scalar types.
        if value == "UNPROCESSED":
            return click.UNPROCESSED
        return {
            "STRING": click.STRING,
            "INT": click.INT,
            "FLOAT": click.FLOAT,
            "BOOL": click.BOOL,
            "UUID": click.UUID,
            "int": int,
            "float": float,
            "str": str,
            "bool": bool,
        }[value]
    kind = value["kind"]
    options = {"case_sensitive": value["case_sensitive"]} if "case_sensitive" in value else {}
    if kind == "Choice":
        return click.Choice(value["choices"], **options)
    if kind == "StrEnum":
        # The functional API receives only validated enum labels and string
        # values. No report class body, methods, bases, or imports are loaded.
        choices = enum.StrEnum(value["name"], dict(value["members"]), module="example")
        return click.Choice(list(choices), **options)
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
    if "env" in kwargs:
        kwargs["env"] = {_PREFIX + key: v for key, v in kwargs["env"].items()}
    return kwargs


# These two inert data markers distinguish flag classes without constructing
# a class from a report, importing it, or giving it application behavior.
class FirstFlag:
    pass


class SecondFlag:
    pass


def _build_param(click, param, converter=None, *, trace=None):
    attrs = param["attrs"].copy()
    if "class_flag" in param:
        attrs["flag_value"] = FirstFlag if param["class_flag"] == "first" else SecondFlag
    if "type" in attrs:
        attrs["type"] = _build_type(click, attrs["type"])
    if converter is not None:
        attrs["type"] = converter
    for key in ("default", "flag_value"):
        if key in param["attrs"]:
            attrs[key] = _decode(attrs[key])
    if "envvar" in attrs:
        names = attrs["envvar"]
        attrs["envvar"] = _PREFIX + names if type(names) is str else [_PREFIX + name for name in names]
    if param.get("observe_name"):
        _require(trace is not None)

        def observe_name(ctx, parameter, value):
            trace.append({"options": list(parameter.opts), "name": parameter.name, "value": repr(value)})
            return value

        attrs["callback"] = observe_name
    if "observe" in param:
        _require(trace is not None)
        watch = param["observe"]

        def observe_context(ctx, parameter, value):
            if len(trace) < 12:
                step = {"name": parameter.name, "value": repr(value)}
                if watch["kind"] == "params":
                    step["available"] = list(ctx.params)
                elif watch["kind"] == "subcommand":
                    step["invoked_subcommand"] = ctx.invoked_subcommand
                trace.append(step)
            return value if watch["returns"] == "value" else None

        attrs["callback"] = observe_context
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


def _build_command(click, command, calls, inputs, siblings=None):
    names = []

    @click.pass_context
    def capture(ctx, /, **params):
        # The explicit context works even on 3.x and 4.x, before
        # get_current_context existed. A user's option can still be named ctx.
        observed = {"command": ctx.info_name}
        if any("class_flag" in p for p in command["params"]):
            # 8.3 can instantiate a callable default. Its representation
            # has a process address and could never be the user's class.
            # The question in this probe is exclusively about Python types.
            observed["types"] = {k: type(v).__name__ for k, v in params.items()}
        else:
            values = _display(params, command, inputs)
            observed["params"] = values
            if values != repr(params):
                observed["object_addresses_removed"] = True
        if command.get("context_color"):
            observed["context_color"] = ctx.color
        if command.get("show_settings"):
            if hasattr(ctx, "show_default"):
                observed["show_default"] = ctx.show_default
            if hasattr(ctx, "help_option_names"):
                observed["help_option_names"] = list(ctx.help_option_names)
        if names:
            if any("observe" in p for p in command["params"]):
                observed["callback_trace"] = names.copy()
                if any(p.get("observe", {}).get("kind") == "subcommand" for p in command["params"]):
                    observed["invoked_subcommand"] = ctx.invoked_subcommand
            else:
                observed["option_names"] = names.copy()
            names.clear()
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
        if "exception" in command:
            error = click.ClickException(command["exception"]["message"])
            for note in command["exception"]["notes"]:
                error.add_note(note)
            raise error
        if "default_child" in command and ctx.invoked_subcommand is None:
            return ctx.invoke(children[command["default_child"]])
        if "dispatch" in command:
            dispatch = command["dispatch"]
            if dispatch.get("forward"):
                return ctx.forward(siblings[dispatch["target"]])
            kwargs = {key: _decode(value) for key, value in dispatch["kwargs"].items()}
            return ctx.invoke(siblings[dispatch["target"]], **kwargs)
        if "returns" in command:
            return params[command["returns"]]

    attrs = command["attrs"].copy()
    if "context_settings" in attrs:
        attrs["context_settings"] = _settings(attrs["context_settings"])
    params = [_build_param(click, item, trace=names) for item in command["params"]]
    if "commands" in command:
        group = click.Group(command["name"], params=params, callback=capture, **attrs)
        children = {}
        for child in command["commands"]:
            target = _build_command(click, child, calls, inputs, children)
            label = child.get("registered_as", child["name"])
            children[label] = target
            group.add_command(target, label)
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


def _parser_only(click, spec):
    """Observe a truncated declaration without invoking a missing command."""
    inputs = json.dumps(spec, ensure_ascii=False)
    command = _build_command(click, spec["command"], [], inputs)
    with click.Context(command, info_name=command.name, **(command.context_settings or {})) as ctx:
        try:
            remaining = command.parse_args(ctx, list(spec["argv"]))
        except click.UsageError as exc:
            return {"exception": type(exc).__name__, "message": exc.format_message()}
        return {"params": _display(ctx.params, spec["command"], inputs), "remaining": remaining}


def _include_warnings(observation, captured):
    # Include Click diagnostics, excluding path- and line-dependent prefixes.
    notices = list(dict.fromkeys(str(w.message) for w in captured if issubclass(w.category, UserWarning)))
    if notices:
        observation["warnings"] = notices[:6]
    return observation


def _prompt(click, runner, spec):
    """Exercise the option prompt even if the caller did not supply argv."""
    option = _build_param(click, spec["param"])
    observation = {}

    @click.pass_context
    def ask(ctx):
        answer = option.prompt_for_value(ctx)
        observation["value"] = repr(answer)

    cmd = click.Command("example", callback=ask)
    result = runner.invoke(cmd, [], input=_PromptInput(spec["input"]), standalone_mode=False)
    observation["output"] = result.output
    if result.exception is not None:
        observation["exception"] = type(result.exception).__name__
    return observation


def _parameter_observation(click, spec):
    """Distinguish construction errors from defaults that fail at conversion."""
    result = {}
    try:
        item = _build_param(click, spec["param"])
    except (TypeError, ValueError, AttributeError) as exc:
        return {"stage": "construction", "exception": type(exc).__name__}
    if spec["operation"] == "name":
        result["name"] = item.name
        if "callback_key" in spec:
            result["matches_callback"] = item.name == spec["callback_key"]
        return result
    result["type"] = type(item.type).__name__
    stage = "get_default"
    with click.Context(click.Command(spec["command_name"])) as ctx:
        try:
            value = item.get_default(ctx)
            if spec["operation"] == "process_default":
                stage = "process_value"
                value = item.process_value(ctx, value)
            result["value"] = repr(value)
        except (click.ClickException, TypeError, ValueError) as exc:
            result.update(stage=stage, exception=type(exc).__name__)
    return result


def _main_observation(click, runner, spec):
    # An implicit standalone exit can swallow a normal callback return.
    # Catch that exit here rather than relying on Result.return_value,
    # which was not available in older runner versions.
    calls = []
    command = spec["command"]
    if "callback_result" in spec:

        def capture(**params):
            calls.append(
                {
                    "command": spec["prog_name"],
                    "params": repr(params),
                    "returned": repr(spec["callback_result"]),
                }
            )
            return spec["callback_result"]

        params = [_build_param(click, item) for item in command["params"]]
        cmd = click.Group(command["name"], params=params, callback=capture, **command["attrs"])
    else:
        cmd = _build_command(click, command, calls, json.dumps(spec, ensure_ascii=False))
    options = {"standalone_mode": spec["standalone_mode"]} if "standalone_mode" in spec else {}
    with runner.isolation(input=_PromptInput("")):
        try:
            value = cmd.main(args=[], prog_name=spec.get("prog_name", cmd.name), **options)
        except SystemExit as exc:
            return {"calls": calls, "returned": False, "exception": "SystemExit", "exit_code": exc.code}
    return {"calls": calls, "returned": True, "value": repr(value)}


def measure(spec: dict):
    validate(spec)
    import click
    from click.testing import CliRunner

    action = spec["action"]
    if action == "parameter":
        return _parameter_observation(click, spec)
    if action == "main":
        return _main_observation(click, CliRunner(), spec)
    if action in ("call", "convert"):
        kind = _build_type(click, spec["type"])
        value = _decode(spec["value"])
        result = kind(value) if action == "call" else kind.convert(value, None, None)
        return {"type": type(result).__name__, "value": repr(result)}
    if action == "count":
        return _count_conversions(click, CliRunner(), spec)
    if action == "reuse":
        return _check_reuse(click, CliRunner(), spec)
    if action == "prompt":
        return _prompt(click, CliRunner(), spec)
    if action in ("help", "parse"):
        with warnings.catch_warnings(record=True) as captured:
            warnings.simplefilter("always", UserWarning)
            if action == "parse":
                result = _parser_only(click, spec)
            else:
                command = _build_command(click, spec["command"], [], "")
                with click.Context(
                    command,
                    info_name=spec.get("prog_name", command.name),
                    **(command.context_settings or {}),
                ) as ctx:
                    result = {"output": command.get_help(ctx)}
        return _include_warnings(result, captured)
    runner = CliRunner(**_settings(spec["runner"]))
    if action == "runner":
        return {"constructed": True}
    if action == "stderr":

        @click.pass_context
        def exit_command(ctx):
            ctx.exit(spec.get("exit_code", 0))

        result = runner.invoke(click.Command("example", callback=exit_command), [])
        return {"exit_code": result.exit_code, "stderr_accessible": result.stderr is not None}
    calls = []
    settings = _settings(spec["invoke"])
    if spec.get("script"):
        # 3.x to 6.x forward prog_name twice when supplied to invoke().
        # A shell transcript supplies an executable label, not a runner
        # keyword. Use the same documented label hook on every release.
        label = settings.pop("prog_name")

        class ScriptRunner(CliRunner):
            def get_default_prog_name(self, cli):
                return label

        runner = ScriptRunner()
    settings["input"] = _PromptInput(settings.get("input", ""))
    with warnings.catch_warnings(record=True) as captured:
        warnings.simplefilter("always", UserWarning)
        command = _build_command(click, spec["command"], calls, json.dumps(spec, ensure_ascii=False))
        result = runner.invoke(command, list(spec["argv"]), **settings)
    observation = {"exit_code": result.exit_code, "calls": calls}
    if "returns" in spec["command"]:
        if hasattr(result, "return_value"):
            observation["return_value"] = repr(result.return_value)
        else:
            observation["return_value_available"] = False
    if result.exception is not None:
        observation["exception"] = type(result.exception).__name__
    if result.output:
        observation["output"] = result.output
    if "echo" in spec["command"] and hasattr(result, "stdout"):
        # Releases before 7.0 expose only merged output.
        observation["stdout"] = result.stdout
        try:
            observation["stderr"] = result.stderr
        except ValueError:
            observation["stderr"] = None
    return _include_warnings(observation, captured)


def control() -> bool:
    import click
    from click.testing import CliRunner

    seen = []
    command = click.Command(
        "example", params=[click.Option(["--n"], type=int)], callback=lambda n: seen.append(n)
    )
    result = CliRunner().invoke(command, ["--n", "3"])
    return result.exit_code == 0 and seen == [3]

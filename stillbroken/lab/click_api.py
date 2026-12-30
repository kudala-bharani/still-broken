"""Small, fixed Click API observations independent of a user's program.

An issue may identify a public API rather than a command. Derive a plan from
literal data or an explicit, narrow claim. No application function, import,
attribute chain or string of Python from the report enters these operations.
"""

from __future__ import annotations

import contextlib
import inspect
import io
import re
import sys
import warnings

from .literals import validate_value
from .unavailable import Unavailable

# Each exported name and method is an independently inspectable public symbol.
# This is deliberately not the set of arbitrary names present on the module.
_EXPORT_GROUPS = {
    "": (
        "Abort Argument BOOL BadArgumentUsage BadOptionUsage BadParameter BaseCommand Choice ClickException "
        "Command CommandCollection Context DateTime Exit FLOAT File FileError FloatRange Group HelpFormatter "
        "HelpOption INT IntRange MissingParameter MultiCommand NoSuchCommand NoSuchOption Option OptionParser "
        "ParamType Parameter ParameterSource Path STRING Tuple UNPROCESSED UUID UsageError argument command "
        "confirm confirmation_option echo format_filename get_binary_stream get_current_context get_os_args "
        "get_terminal_size get_text_stream group help_option make_pass_decorator option pass_context "
        "pass_obj progressbar prompt secho style unstyle version_option wrap_text"
    ),
    "termui": "confirm get_terminal_size progressbar prompt secho style unstyle",
    "types": (
        "BOOL Choice DateTime FLOAT File FloatRange INT IntRange ParamType Path STRING Tuple UNPROCESSED UUID "
        "BoolParamType CompositeParamType FloatParamType IntParamType StringParamType convert_type"
    ),
    "core": "Argument BaseCommand Command CommandCollection Context Group MultiCommand Option Parameter ParameterSource",
    "decorators": "HelpOption argument command confirmation_option group help_option make_pass_decorator option pass_context pass_meta_key pass_obj version_option",
    "exceptions": "Abort BadArgumentUsage BadOptionUsage BadParameter ClickException Exit FileError MissingParameter NoArgsIsHelpError NoSuchCommand NoSuchOption UsageError",
    "formatting": "HelpFormatter wrap_text",
    "testing": "CliRunner Result",
    "utils": "echo format_filename get_binary_stream get_os_args get_text_stream make_default_short_help",
}
EXPORTS = frozenset(
    (prefix + "." if prefix else "") + name
    for prefix, names in _EXPORT_GROUPS.items()
    for name in names.split()
)


def _exported(click, symbol):
    from click import core, decorators, exceptions, formatting, termui, testing, types, utils

    modules = {
        "": click,
        "core": core,
        "decorators": decorators,
        "exceptions": exceptions,
        "formatting": formatting,
        "termui": termui,
        "testing": testing,
        "types": types,
        "utils": utils,
    }
    namespace, _, name = symbol.rpartition(".")
    return {"exported": hasattr(modules[namespace], name)}


_METAVAR = (
    "ParamType.get_metavar",
    "Choice.get_metavar",
    "Parameter.make_metavar",
    "Argument.make_metavar",
    "Option.make_metavar",
    "ParamType.get_missing_message",
)
_FLAGS = {
    "fg",
    "bg",
    "bold",
    "dim",
    "underline",
    "overline",
    "italic",
    "blink",
    "reverse",
    "strikethrough",
    "reset",
}
_ECHO = {"nl", "err", "color"}
_PROMPT = {"default", "prompt_suffix", "show_default", "err"}
_METHODS = {
    "echo": _ECHO,
    "secho": _ECHO | _FLAGS,
    "style": _FLAGS,
    "str_exception": _FLAGS,
    "exception_color": _FLAGS,
    "unstyle": set(),
    "make_default_short_help": {"max_length"},
    "wrap_text": {"width", "initial_indent", "subsequent_indent", "preserve_paragraphs"},
    "prompt": _PROMPT | {"confirmation_prompt", "hide_input", "show_choices"},
    "confirm": _PROMPT | {"abort"},
    "confirmation_option": {"help", "prompt", "confirmation_prompt", "show_default"},
    "raise_exception": set(),
    "batch": {"batch_size"},
}
_NO_ARGS = {
    "source_callback",
    "stream_identity",
    "command_name",
    "after_yield",
    "resource_exit",
    "unnamed_type",
    "custom_command_class",
}


def _require(ok):
    if not ok:
        raise ValueError("Use a supported, explicit Click API example.")


def _line(value, size=240):
    return type(value) is str and len(value) <= size and value.isprintable()


def _entry(value):
    return value is None or type(value) in (int, float, bool, str)


def validate(spec: dict) -> None:
    _require(type(spec) is dict and spec.get("action") == "api")
    name = spec.get("function")
    _require(type(name) is str)
    keys = set(spec) - {"action", "function"}
    if name in _NO_ARGS:
        _require(not keys)
        return
    if name in ("public_export", "metavar_signature"):
        _require(keys == {"symbol"} and type(spec["symbol"]) is str)
        _require(spec["symbol"] in (EXPORTS if name == "public_export" else _METAVAR))
        return
    if name == "passed_objects":
        _require(keys == {"outer"} and spec["outer"] in ("list", "dict"))
        return
    if name == "next_progress":
        _require(keys == {"steps"} and type(spec["steps"]) is int and 1 <= spec["steps"] <= 32)
        return
    if name == "group_exit":
        _require(keys == {"program"} and _line(spec["program"], 88))
        _require(re.fullmatch(r"[\w][\w.+-]*", spec["program"]))
        return
    if name == "processor":
        _require(keys == {"default", "text", "reply"} and _line(spec["text"]))
        _require(_entry(spec["default"]) and spec["default"] is not None)
        validate_value(spec["default"])
        _require(_line(spec["reply"]) and bool(spec["reply"]))
        return
    if name == "invoke_streams":
        _require(keys in ({"mix_stderr"}, {"mix_stderr", "catch_exceptions"}))
        _require(all(type(spec[k]) is bool for k in keys))
        return
    if name == "end_options":
        _require(keys == {"allow_interspersed_args", "ignore_unknown_options"})
        _require(all(type(spec[k]) is bool for k in keys))
        return
    _require(name in _METHODS and keys >= {"value", "options"})
    value, options = spec["value"], spec["options"]
    _require(type(options) is dict and options.keys() <= _METHODS[name])
    validate_value(value)
    validate_value(options)
    for k, v in options.items():
        if k == "width":
            _require(type(v) is int and 8 <= v <= 256)
        elif k == "batch_size":
            _require(type(v) is int and 1 <= v <= 32)
        elif k == "max_length":
            _require(type(v) is int and 1 <= v <= 512)
        elif k in {"fg", "bg"}:
            _require(v is None or _line(v, 32) or type(v) is int and 0 <= v <= 255)
        elif k == "default":
            _require(_entry(v) and (type(v) is not str or _line(v)))
        elif k in {"initial_indent", "subsequent_indent", "prompt_suffix"}:
            _require(_line(v, 24))
        elif k in {"help", "prompt"}:
            _require(_line(v))
        elif k in {"confirmation_prompt", "show_default"}:
            _require(type(v) is bool or _line(v))
        else:
            _require(type(v) is bool)
    if name in ("prompt", "confirm"):
        _require(keys in ({"value", "options", "input"}, {"value", "options", "input", "read_first"}))
        _require(_line(value) and type(spec["input"]) is str)
        data = spec["input"]
        _require(len(data) <= 240 and data.count("\n") <= 4 and all(_line(s) for s in data.split("\n")))
        if "read_first" in spec:
            _require(spec["read_first"] is True and data.endswith("\n"))
        # No private answers are ever modelled. For hidden confirmation
        # only the explicitly reported case of consecutive blank lines exists.
        if options.get("hide_input"):
            _require(keys == {"value", "options", "input"} and data in ("\n", "\n\n"))
            _require(options.get("default") in ("", None))
        return
    if name == "str_exception":
        _require(keys == {"value", "options", "suffix"} and _line(value) and _line(spec["suffix"]))
        return
    _require(keys == {"value", "options"})
    if name == "exception_color":
        _require(_line(value) and options)
    elif name == "batch":
        _require(type(value) is list and len(value) <= 32 and all(_entry(x) for x in value))
        _require(set(options) == {"batch_size"})
    elif name == "confirmation_option":
        _require(value is None and ("help" in options or "prompt" in options))
    elif name in ("echo", "secho", "style"):
        _require(
            _entry(value) or type(value) is list and len(value) <= 32 and all(_entry(x) for x in value)
        )
    else:
        _require(type(value) is str or (value is None and name == "make_default_short_help"))


@contextlib.contextmanager
def _streams(data=""):
    # Click writes to both text handles and their buffers. Plain StringIO
    # conflates unsupported binary writes with actual package exceptions.
    def stream(content=""):
        return io.TextIOWrapper(io.BytesIO(content.encode("utf-8")), encoding="utf-8", write_through=True)

    original = sys.stdin
    with stream(data) as source, stream() as out, stream() as err:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            sys.stdin = source
            try:
                yield out, err
            finally:
                sys.stdin = original


def _content(handle):
    handle.flush()
    return handle.buffer.getvalue().decode("utf-8")


def _custom_registration(click):
    if not hasattr(click.Group, "command_class"):
        raise Unavailable("Missing custom command_class support.")

    class Marker(click.Command):
        pass

    class Root(click.Group):
        command_class = Marker

    def child():
        pass

    root = Root("root")
    try:
        command = root.command(child)
    except AssertionError:
        return {"exception": "AssertionError"}
    return {
        "uses_command_class": type(command) is Marker,
        "registered": root.commands.get("child") is command,
    }


def _passed_objects(click, runner, outer):
    if not hasattr(click, "make_pass_decorator"):
        raise Unavailable("Missing chained decorator support.")

    first, last = (list, dict) if outer == "list" else (dict, list)
    passed = []

    @click.make_pass_decorator(first, ensure=True)
    @click.make_pass_decorator(last, ensure=True)
    def collect(*items):
        passed.append(items)

    root = click.Group("root", callback=collect, chain=True)
    root.add_command(click.Command("first", callback=collect))
    root.add_command(click.Command("second", callback=collect))
    run = runner.invoke(root, ["first", "second"])
    if run.exception is not None:
        return {"exit_code": run.exit_code, "exception": type(run.exception).__name__}

    def shared(kind):
        # A version can omit an argument or pass two objects of the same
        # type. Report the actual argument types instead of a harness error.
        objects = [[obj for obj in items if type(obj) is kind] for items in passed[1:]]
        if len(objects) == 2 and all(len(row) == 1 for row in objects):
            return objects[0][0] is objects[1][0]
        return None

    return {
        "exit_code": run.exit_code,
        "argument_types": [[type(obj).__name__ for obj in items] for items in passed],
        "children_share_dictionary": shared(dict),
        "children_share_list": shared(list),
    }


def _resource_exit(click):
    if not hasattr(click.Context, "with_resource"):
        raise Unavailable("Missing Click context manager API.")

    observation = {"entered": False, "exit_called": False}
    expected = RuntimeError("fixed")

    class Record:
        def __enter__(self):
            observation["entered"] = True
            return self

        def __exit__(self, kind, error, trace):
            observation.update(
                exit_called=True,
                received_type=kind is RuntimeError,
                received_exception=error is expected,
                received_traceback=trace is not None,
            )

    try:
        with click.Context(click.Command("trial")) as ctx:
            ctx.with_resource(Record())
            raise expected
    except RuntimeError as error:
        if error is not expected:
            raise
    return observation


def _progress(click, steps):
    # Match the branch for a visible progress bar but never access a real
    # terminal. The stream contents may include timings and are not observed.
    class Display(io.StringIO):
        def isatty(self):
            return True

    def observe(use_next):
        with Display() as out:
            with click.progressbar(list(range(steps)), file=out) as bar:
                if use_next:
                    if not hasattr(bar, "__next__"):
                        raise Unavailable("Missing progress bar iterator protocol support.")
                    values = [next(bar) for _ in range(steps)]
                else:
                    values = list(bar)
            return {"consumed": len(values), "position": bar.pos}

    return {"next": observe(True), "iteration": observe(False)}


def _group(click, runner, spec):
    action = spec["function"]
    if action == "after_yield":
        marks = []

        @contextlib.contextmanager
        def around():
            marks.append("enter")
            yield
            marks.append("after_yield")

        command = click.Command("trial", callback=lambda: marks.append("callback"))
        result = {"order": marks}
        try:
            with around():
                command(args=[], prog_name="trial")
        except SystemExit as signal:
            result["exit_code"] = signal.code
            result["exception"] = "SystemExit"
        return result
    if action == "source_callback":
        seen = []
        source = click.Group("source", callback=lambda: seen.append("source"))
        source.add_command(click.Command("child", callback=lambda: seen.append("child")))
        combined = click.CommandCollection(name="combined", sources=[source])
        result = runner.invoke(combined, ["child"])
        return {"exit_code": result.exit_code, "callbacks": seen}
    if action == "group_exit":
        program = spec["program"]
        group = click.Group(program)
        group.add_command(click.Command("child"))

        def check(args):
            # Before Click 7, invoke already supplied the command name. An
            # explicit prog_name here causes a duplicate-keyword failure.
            result = runner.invoke(group, args)
            return {"exit_code": result.exit_code, "usage_shown": "Usage:" in result.output}

        return {"without_arguments": check([]), "explicit_help": check(["--help"])}
    if action == "invoke_streams":
        options = {k: spec[k] for k in ("mix_stderr", "catch_exceptions") if k in spec}
        result = runner.invoke(click.Command("trial", callback=lambda: None), [], **options)
        observation = {"exit_code": result.exit_code}
        if result.exception is not None:
            observation["exception"] = type(result.exception).__name__
        return observation
    if action == "stream_identity":
        observed = {}

        def capture():
            observed.update(
                same_stream=sys.stdout is sys.stderr,
                stdout_replaced=sys.stdout is not out,
                stderr_replaced=sys.stderr is not err,
            )

        with _streams() as (out, err):
            result = runner.invoke(click.Command("capture", callback=capture), [])
        return {"exit_code": result.exit_code, **observed}
    if action == "command_name":

        def sample_command():
            pass

        wrapped = click.command()(sample_command)
        return {
            "original": sample_command.__name__,
            "name": wrapped.name,
            "wrapped_name": getattr(wrapped, "__name__", None),
        }
    if action == "end_options":
        if not hasattr(click, "UNPROCESSED"):
            raise Unavailable("Missing Click input type.")
        settings = {key: spec[key] for key in ("allow_interspersed_args", "ignore_unknown_options")}
        option = click.Option(["--example"], is_flag=True)
        args = click.Argument(["values"], type=click.UNPROCESSED, nargs=-1)
        command = click.Command("sample", params=[option, args])

        def parse(argv):
            with click.Context(command, info_name="sample", **settings) as ctx:
                remaining = command.parse_args(ctx, list(argv))
                return {
                    "argv": argv,
                    "flag": ctx.params["example"],
                    "values": list(ctx.params["values"]),
                    "extra": remaining,
                }

        return {"with_separator": parse(["--", "--example"]), "without_separator": parse(["--example"])}
    raise ValueError("Unsupported Click operation.")


def _signature(click, symbol):
    fn = {
        "ParamType.get_metavar": click.ParamType,
        "Choice.get_metavar": click.Choice,
        "Parameter.make_metavar": click.Parameter,
        "Argument.make_metavar": click.Argument,
        "Option.make_metavar": click.Option,
        "ParamType.get_missing_message": click.ParamType,
    }[symbol]
    method = getattr(fn, symbol.partition(".")[2], None)
    if method is None:
        raise Unavailable("Missing Click method.")
    params = inspect.signature(method).parameters
    return {
        "parameters": [p for p in params if p != "self"],
        "required": [k for k, v in params.items() if k != "self" and v.default is inspect.Parameter.empty],
    }


def _processor(click, spec):
    def trial(reply):
        calls = []

        def identity(value):
            calls.append({"type": type(value).__name__, "value": value})
            return value

        with _streams(reply + "\n"):
            click.prompt(spec["text"], default=spec["default"], value_proc=identity)
        return {"count": len(calls), "calls": calls}

    return {"explicit": trial(spec["reply"]), "accept_default": trial("")}


def _hidden_prompt(click, runner, spec):
    from .click_schema import _PromptInput

    observation = {}

    def ask():
        answer = click.prompt(spec["value"], **spec["options"])
        observation["accepted_empty"] = answer == ""

    result = runner.invoke(click.Command("trial", callback=ask), [], input=_PromptInput(spec["input"]))
    observation.update(exit_code=result.exit_code, output=result.output)
    if result.exception is not None:
        observation["exception"] = type(result.exception).__name__
    return observation


def _exception_color(click, spec):
    if not hasattr(click.Context(click.Command("trial")), "color"):
        raise Unavailable("Missing Click context color setting.")
    style = spec["options"]
    message = spec["value"]

    class Styled(click.ClickException):
        def format_message(self):
            return click.style(self.message, **style)

    def run(force):
        @click.pass_context
        def fail(ctx):
            if force:
                ctx.color = True
            click.secho(message, **style)
            raise Styled(message)

        result = {}
        with _streams() as (out, err):
            try:
                click.Command("trial", callback=fail).main(args=[], prog_name="trial")
            except SystemExit as exit_signal:
                result["exit_code"] = exit_signal.code
            result.update(stdout=_content(out), stderr=_content(err))
        return result

    return {"default": run(False), "context_color_true": run(True)}


def _direct(click, spec):
    action = spec["function"]
    opts, value = spec["options"], spec["value"]
    if action == "batch":
        from click import core

        if not hasattr(core, "batch"):
            raise Unavailable("Missing Click batch helper.")
        return {"batches": [list(group) for group in core.batch(value, opts["batch_size"])]}
    if action == "make_default_short_help":
        from click import utils

        if not hasattr(utils, "make_default_short_help"):
            raise Unavailable("Missing Click help utility.")
        return {"short_help": utils.make_default_short_help(value, **opts)}
    if action == "wrap_text":
        if not hasattr(click, "wrap_text"):
            raise Unavailable("Missing Click wrapping utility.")
        return {"text": click.wrap_text(value, **opts)}
    if action == "unstyle":
        return {"text": click.unstyle(value)}
    if action == "style":
        return {"text": click.style(value, **opts)}
    if action == "exception_color":
        return _exception_color(click, spec)
    if action == "str_exception":
        message = click.style(value, **opts) + spec["suffix"]
        err = click.ClickException(message)
        return {"str": str(err), "message": err.message}
    result = {}
    with _streams(spec.get("input", "")) as (out, err):
        if action == "echo":
            click.echo(value, **opts)
        elif action == "secho":
            click.secho(value, **opts)
        elif action == "raise_exception":

            def fail():
                raise click.ClickException(value)

            try:
                click.Command("trial", callback=fail).main(args=[], prog_name="trial")
            except SystemExit as exit_signal:
                result["exit_code"] = exit_signal.code
        elif action == "confirmation_option":

            def acknowledge():
                result["called"] = True

            cmd = click.command()(click.confirmation_option(**opts)(acknowledge))
            try:
                cmd.main(args=[], prog_name="trial")
            except SystemExit as exit_signal:
                result["exit_code"] = exit_signal.code
        elif action in ("prompt", "confirm"):
            if spec.get("read_first"):
                result["stdin_read"] = click.get_text_stream("stdin").read()
            try:
                ask = click.prompt if action == "prompt" else click.confirm
                result["returned"] = ask(value, **opts)
            except (click.Abort, EOFError) as error:
                result["exception"] = type(error).__name__
        result.update(stdout=_content(out), stderr=_content(err))
    return result


def measure(spec: dict):
    validate(spec)
    import click
    from click.testing import CliRunner

    action = spec["function"]
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        if action == "public_export":
            # Always use one of our own imports. Never invoke a symbol.
            return _exported(click, spec["symbol"])
        if action == "unnamed_type":
            if not hasattr(click.ParamType, "to_info_dict"):
                raise Unavailable("Missing Click type metadata API.")

            class Unnamed(click.ParamType):
                pass

            return Unnamed().to_info_dict()
        if action == "custom_command_class":
            return _custom_registration(click)
        if action == "passed_objects":
            return _passed_objects(click, CliRunner(), spec["outer"])
        if action == "next_progress":
            return _progress(click, spec["steps"])
        if action == "resource_exit":
            return _resource_exit(click)
        if action == "processor":
            return _processor(click, spec)
        if action == "metavar_signature":
            return _signature(click, spec["symbol"])
        if action in _NO_ARGS or action in ("end_options", "group_exit", "invoke_streams"):
            return _group(click, CliRunner(), spec)
        if action == "prompt" and spec["options"].get("hide_input"):
            return _hidden_prompt(click, CliRunner(), spec)
        return _direct(click, spec)


def infer(text: str) -> list[dict]:
    from .click_language import candidates

    if type(text) is not str or not 1 <= len(text) <= 32000 or "\0" in text:
        return []
    valid = []
    for case in candidates(text):
        try:
            validate(case["spec"])
        except (ValueError, TypeError, OverflowError, RecursionError):
            continue
        evidence = case["evidence"]
        if (
            any(not fragment or fragment not in text for fragment in evidence)
            or sum(map(len, evidence)) > 1536
        ):
            continue
        if not any(before["spec"] == case["spec"] for before in valid):
            valid.append(case)
            if len(valid) == 4:
                break
    return valid

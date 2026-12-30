"""Bounded Click fixtures when ordinary command construction loses the behavior.

The report can supply data and choose a fixed observation. It cannot supply
callables or class bodies. A Path is usable only as a declaration-time marker,
never in a parser, a parameter conversion, or a call with a filename.
"""

from __future__ import annotations

import json
import keyword
import warnings

from . import click_schema as schema
from .click_schema import _list, _mapping, _matches, _require, _text

_TIME_FORMATS = {
    "%Y-%m-%d",
    "%Y/%m/%d",
    "%Y%m%d",
    "%H:%M",
    "%H:%M:%S",
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%d %H:%M:%S",
    "%d/%m/%Y",
    "%m/%d/%Y",
}


def _identifier(value):
    _matches(value, r"[A-Za-z][A-Za-z0-9_]{0,62}")
    _require(not keyword.iskeyword(value))


def _parameter(param):
    schema._parameter(param)
    _require(param.keys() == {"kind", "decls", "attrs"})


def _plain(command):
    _require(command.keys() <= {"name", "attrs", "params", "commands"})
    for p in command["params"]:
        _parameter(p)
        _require(not p["attrs"].get("prompt"))
    for child in command.get("commands", []):
        _plain(child)


def _invocation(spec, extra):
    _mapping(spec, {"action", "operation", "request", *extra}, exact=True)
    req = spec["request"]
    schema.validate(req)
    _require(req["action"] == "invoke" and req.get("script"))
    _require(req["invoke"].keys() <= {"prog_name", "env", "auto_envvar_prefix"})
    _plain(req["command"])
    return req["command"], req["argv"]


def _isolated(spec, fields):
    _mapping(spec, {"action", "operation", *fields}, exact=True)


def _invalid_declaration(param, path):
    """Permit a single unsupported shape only at decoration time.

    This route cannot pass argv, invoke handlers or convert values. In
    particular, strings in 'default' cannot reach a Path converter.
    """
    _mapping(param, {"kind", "decls", "attrs"}, exact=True)
    attrs = param["attrs"]
    _require(type(attrs) is dict and type(path) is bool)
    if param["kind"] == "argument":
        labels = _list(param["decls"], 3, 1)
        for label in labels:
            _matches(label, r"(?:--?)?[A-Za-z][A-Za-z0-9_.-]*")
        _require(len(labels) > 1 or "help" in attrs)
        if path:
            _require(attrs.keys() <= {"nargs", "required", "multiple", "metavar"})
    else:
        _require(param["kind"] == "option" and not path)
        labels = _list(param["decls"], 5, 1)
        invalid = 0
        for label in labels:
            if type(label) is str:
                _matches(label, r"(?:--?)?[A-Za-z][A-Za-z0-9_.-]*")
            else:
                schema._number(label)
                invalid += 1
        bad_count = type(attrs.get("nargs")) is int and attrs["nargs"] in (0, -1)
        _require(invalid == 1 and len(labels) >= 2 or invalid == 0 and bad_count)
    if "help" in attrs:
        schema._help_text(attrs["help"])
    if "default" in attrs:
        schema._literal(attrs["default"])
        _require(type(attrs["default"]) in (str, int, bool, float))
    if "nargs" in attrs:
        _require(type(attrs["nargs"]) is int and -1 <= attrs["nargs"] <= 8)
    if "metavar" in attrs:
        _text(attrs["metavar"])
    for flag in ("required", "multiple"):
        _require(type(attrs.get(flag, False)) is bool)
    _require(attrs.keys() <= {"nargs", "required", "multiple", "metavar", "help", "default"})


def validate(spec):
    try:
        _validate(spec)
    except (KeyError, TypeError, AttributeError, IndexError, RecursionError, OverflowError) as exc:
        raise ValueError("Invalid Click fixture.") from exc


def _validate(spec):
    _require(type(spec) is dict and spec.get("action") == "contract")
    op = spec.get("operation")
    _require(type(op) is str)
    if op == "binding":
        _isolated(spec, {"params", "required", "optional"})
        for param in _list(spec["params"], 10, 1):
            _parameter(param)
        names = _list(spec["required"], 12) + _list(spec["optional"], 12)
        for name in names:
            _identifier(name)
        _require(0 < len(names) == len(set(names)) <= 12)
    elif op == "help_layout":
        _isolated(spec, {"command"})
        cmd = spec["command"]
        schema.validate({"action": "help", "command": cmd})
        _plain(cmd)
        _require(not cmd["params"] and cmd.get("commands") == [])
        _require(cmd["attrs"].keys() == {"help", "context_settings"})
        context = cmd["attrs"]["context_settings"]
        _require(
            context.keys() <= {"help_option_names", "show_default", "terminal_width", "max_content_width"}
        )
        names = context.get("help_option_names", [])
        _require(len(names) == len(set(names)) and all(n.startswith("-") for n in names))
        _require({n.startswith("--") for n in names} == {True, False})
    elif op == "declaration":
        _isolated(spec, {"param", "path"})
        _invalid_declaration(spec["param"], spec["path"])
    elif op == "version_declaration":
        _isolated(spec, {"version", "param_decls"})
        _matches(spec["version"], r"[A-Za-z0-9][A-Za-z0-9_.+-]*")
        _matches(spec["param_decls"], r"--?[A-Za-z][A-Za-z0-9_.-]*")
    elif op == "callable_default":
        _isolated(spec, {"decls"})
        _parameter({"kind": "option", "decls": spec["decls"], "attrs": {}})
    elif op == "hidden_empty":
        _isolated(spec, {"param"})
        p = spec["param"]
        _parameter(p)
        attrs = p["attrs"]
        _require(p["kind"] == "option" and attrs.get("prompt"))
        _require(attrs.keys() <= {"prompt", "confirmation_prompt", "type"})
        _require(attrs.get("type", "str") in ("str", "STRING") and not attrs.get("confirmation_prompt"))
    elif op == "result_callback":
        _isolated(spec, {"name", "bare", "legacy"})
        _identifier(spec["name"])
        _require(type(spec["bare"]) is bool and type(spec["legacy"]) is bool)
    elif op == "registration":
        cmd, args = _invocation(spec, {"symbol", "bare"})
        _require(cmd.get("commands") == [] and not cmd["params"] and not cmd["attrs"])
        _require(type(spec["bare"]) is bool and len(args) == 1)
        if spec["symbol"] is None:
            _require(spec["bare"] and args == ["--help"])
        else:
            _identifier(spec["symbol"])
            _matches(args[0], r"(?:--help|[A-Za-z][A-Za-z0-9_-]*)")
    elif op == "version_option":
        cmd, _ = _invocation(spec, {"version"})
        v = spec["version"]
        # Never use automatic package or distribution discovery.
        if type(v) is int:
            _require(1 <= v <= 10**8)
        else:
            _matches(v, r"[A-Za-z0-9][A-Za-z0-9_.+-]*")
        _require("commands" in cmd and not cmd["params"])
    elif op in ("nested_main", "root_args"):
        cmd, args = _invocation(spec, {"target"} if op == "nested_main" else set())
        _require(cmd.get("commands") and args)
        labels = [c["name"] for c in cmd["commands"]]
        _require(args[0] in labels)
        if op == "nested_main":
            _require(spec["target"] in labels and args[0] != spec["target"])
            _require(not any("commands" in c for c in cmd["commands"]))
    else:
        _require(op in ("iterator", "tuple", "metavar", "legacy_callback", "datetime"))
        fields = {"index"}
        if op == "metavar":
            fields.update(("label", "help_option"))
        if op == "datetime":
            fields.add("formats")
        cmd, args = _invocation(spec, fields)
        _require("commands" not in cmd)
        i = spec["index"]
        _require(type(i) is int and 0 <= i < len(cmd["params"]))
        p = cmd["params"][i]
        typ = p["attrs"].get("type")
        if op == "datetime":
            _require(typ is None and len(cmd["params"]) == 1)
            if spec["formats"] is not None:
                for fmt in _list(spec["formats"], 4, 1):
                    _require(type(fmt) is str and fmt in _TIME_FORMATS)
        elif op in ("iterator", "tuple"):
            _require(type(typ) is dict and typ["kind"] == ("Choice" if op == "iterator" else "Tuple"))
            if op == "tuple":
                _require(all(type(t) is str and t in schema.BUILTINS for t in typ["types"]))
        elif op == "metavar":
            _require(args == ["--help"] and typ is None and type(spec["help_option"]) is bool)
            _text(spec["label"], 80)
            _require(spec["label"] and p["kind"] == "argument")
        else:
            _require(p["kind"] == "option")
    _require(len(json.dumps(spec, ensure_ascii=False, separators=(",", ":")).encode()) <= 4096)


def _static(click, spec):
    op = spec["operation"]
    if op == "help_layout":
        # Older versions iterate unordered short aliases. Compare only
        # the order of short vs long options, which survives hash seeding.
        cmd = spec["command"]
        names = cmd["attrs"]["context_settings"]["help_option_names"]
        page = schema.measure({"action": "help", "command": cmd})["output"]
        description, _, options = page.partition("\nOptions:\n")
        flags = next(
            (s.strip().split("  ", 1)[0] for s in options.splitlines() if s.lstrip().startswith("-")), ""
        )
        labels = [flag.strip() for flag in flags.split(",")]
        return {
            "description": description.partition("\n")[2].strip(),
            "declared_order": ["long" if n.startswith("--") else "short" for n in names],
            "displayed_order": ["long" if n.startswith("--") else "short" for n in labels] if flags else [],
            "all_aliases_present": sorted(labels) == sorted(names),
        }
    if op == "binding":
        params = [schema._build_param(click, p) for p in spec["params"]]
        keys = [p.name for p in params if p.expose_value]
        accepted = spec["required"] + spec["optional"]
        return {
            "keywords": keys,
            "missing": [n for n in spec["required"] if n not in keys],
            "unexpected": [k for k in keys if k not in accepted],
        }
    if op == "declaration":
        p = spec["param"]
        factory = click.argument if p["kind"] == "argument" else click.option
        attrs = dict(p["attrs"])
        if spec["path"]:
            attrs["type"] = click.Path()
        wrapped = factory(*p["decls"], **attrs)(lambda **params: None)
        cmd = click.command("example")(wrapped)
        with click.Context(cmd, info_name="example") as ctx:
            return {"name": cmd.params[0].name, "usage": cmd.get_usage(ctx)}
    if op == "version_declaration":
        decorated = click.version_option(version=spec["version"], param_decls=spec["param_decls"])(
            lambda: None
        )
        return {"accepted": bool(click.command("example")(decorated).params)}
    if op == "callable_default":
        # Do not call process_value, Path.convert, or parse any input.
        opt = click.Option(spec["decls"], default=click.Path(), type=click.Path())
        with click.Context(click.Command("example")) as ctx:
            result = opt.get_default(ctx)
        return {"type": type(result).__name__}
    return None


def _prompt(click, runner, spec):
    param = spec["param"]
    option = click.Option(param["decls"], prompt=param["attrs"]["prompt"], hide_input=True)
    replies = []

    @click.pass_context
    def ask(ctx):
        replies.append(option.prompt_for_value(ctx) == "")

    result = runner.invoke(click.Command("example", callback=ask), [], input=schema._PromptInput("\n"))
    return {"accepted_empty": replies == [True], "output": result.output, "exit_code": result.exit_code}


def _register(command, spec, steps):
    def probe():
        steps.append("child")

    if spec["symbol"]:
        # A validated name on our local no-op is all Click needs to infer
        # the label. The report never supplies the function or a code object.
        probe.__name__ = spec["symbol"]
    if spec["bare"]:
        command.command(probe)
    else:
        command.command()(probe)


def _result_callback(click, spec, steps):
    def group():
        steps.append("group")

    def observe(result):
        steps.append("result")

    cmd = click.Group(spec["name"], invoke_without_command=True, callback=group)
    hook = cmd.resultcallback if spec["legacy"] else cmd.result_callback
    if spec["bare"]:
        hook(observe)
    else:
        hook()(observe)
    return cmd


def _install(click, spec, command, steps):
    op = spec["operation"]
    if op == "registration":
        _register(command, spec, steps)
        return
    if op == "version_option":
        click.version_option(version=spec["version"])(command)
        return
    req = spec["request"]
    if op == "root_args":

        @click.pass_context
        def capture(ctx, /, **params):
            steps.append({"leftover": list(ctx.args), "selected": ctx.invoked_subcommand})

        command.callback = capture
        return
    if op == "nested_main":
        target = command.commands[spec["target"]]

        def nested(**params):
            steps.append("sibling")
            # A direct command call takes the process argv again. Pass the
            # exact outer transcript explicitly instead of reading sys.argv.
            return target.main(args=list(req["argv"]), prog_name=req["invoke"]["prog_name"])

        command.commands[req["argv"][0]].callback = nested
        return

    param = command.params[spec["index"]]
    if op == "datetime":
        param.type = click.DateTime(spec["formats"])

        def rendered(**params):
            steps.append({k: str(v) for k, v in params.items()})

        command.callback = rendered
    elif op == "iterator":
        original = req["command"]["params"][spec["index"]]["attrs"]["type"]
        kwargs = {k: v for k, v in original.items() if k == "case_sensitive"}
        param.type = click.Choice((value for value in original["choices"]), **kwargs)
    elif op == "metavar":

        class FixedMetavar(click.ParamType):
            name = "literal"

            def get_metavar(self, param):
                return spec["label"]

        param.type = FixedMetavar()
        if spec["help_option"]:
            click.help_option()(command)
    elif op == "legacy_callback":

        def observe(ctx, value):
            steps.append("two-argument callback")

        param.callback = observe


def _build(click, spec, steps, calls):
    if spec["operation"] == "result_callback":
        return _result_callback(click, spec, steps)
    root = spec["request"]["command"]
    if spec["operation"] == "tuple":
        # A Python type tuple is a shorthand. Supplying click.Tuple instead
        # silently changes the behavior on releases predating that class.
        i = spec["index"]
        params = root["params"].copy()
        p = params.pop(i)
        attrs = p["attrs"].copy()
        kinds = attrs.pop("type")["types"]
        native = tuple(schema._build_type(click, item) for item in kinds)
        replacement = schema._build_param(click, {**p, "attrs": attrs}, converter=native)
        cmd = schema._build_command(click, {**root, "params": params}, calls, "")
        cmd.params.insert(i, replacement)
        return cmd
    cmd = schema._build_command(click, root, calls, json.dumps(spec, ensure_ascii=False))
    _install(click, spec, cmd, steps)
    return cmd


def measure(spec):
    validate(spec)
    import click
    from click.testing import CliRunner

    result = _static(click, spec)
    if result is not None:
        return result
    if spec["operation"] == "hidden_empty":
        return _prompt(click, CliRunner(), spec)

    req = spec.get("request", {"argv": [], "invoke": {"prog_name": spec.get("name")}})
    settings = schema._settings(req["invoke"])
    label = settings.pop("prog_name")

    class Runner(CliRunner):
        def get_default_prog_name(self, cli):
            return label

    calls, steps = [], []
    with warnings.catch_warnings(record=True) as notices:
        warnings.simplefilter("always")
        command = _build(click, spec, steps, calls)
        result = Runner().invoke(command, list(req["argv"]), input=schema._PromptInput(""), **settings)
    observed = {"exit_code": result.exit_code, "calls": calls}
    if result.exception is not None:
        observed["exception"] = type(result.exception).__name__
    if result.output:
        observed["output"] = result.output
    if spec["operation"] == "registration":
        observed["registered"] = list(command.commands)
    if spec["operation"] == "legacy_callback":
        # Historical notices included repr(callback), a per-process address.
        observed["legacy_warning"] = any("legacy parameter callback" in str(n.message) for n in notices)
    if steps or spec["operation"] == "result_callback":
        observed["steps"] = steps
    return observed

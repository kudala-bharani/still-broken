"""Small Click probes that require a real decorator or Command.main.

Declarative command parsing remains in click_schema. This module never
imports a type named in a report, runs an expression from it, or passes
report-supplied application code to Click.
"""

from __future__ import annotations

import json
import re
from typing import Optional

from . import click_schema as schema
from .click_fixture import _identifier, _parameter, _plain
from .click_schema import _mapping, _require

_OPTIONAL = {
    "optional_int": Optional[int],
    "optional_bool": Optional[bool],
    "optional_str": Optional[str],
    "optional_float": Optional[float],
}


def _check(spec):
    _require(type(spec) is dict and spec.get("action") == "declaration")
    op = spec.get("operation")
    _require(type(op) is str)
    if op == "command_name":
        _mapping(spec, {"action", "operation", "symbol", "kind", "child", "bare"}, exact=True)
        _identifier(spec["symbol"])
        _require(spec["kind"] in ("command", "group"))
        _require(type(spec["child"]) is bool and type(spec["bare"]) is bool)
        return
    if op == "entry":
        _mapping(spec, {"action", "operation", "request"}, exact=True)
        req = spec["request"]
        schema.validate(req)
        _require(req["action"] == "invoke" and not req["runner"] and "script" not in req)
        _require(req["invoke"].keys() == {"standalone_mode"})
        cmd = req["command"]
        _plain(cmd)
        _require("commands" not in cmd and "context_settings" not in cmd["attrs"])
        _require(not any("envvar" in p["attrs"] for p in cmd["params"]))
        return
    _mapping(spec, {"action", "operation", "param", "marker"}, exact=True)
    _require(op in ("option_help", "option_type") and type(spec["marker"]) is str)
    p = spec["param"]
    _parameter(p)
    _require(p["kind"] == "option")
    attrs = p["attrs"]
    if op == "option_type":
        _require(spec["marker"] in _OPTIONAL)
        _require(attrs.keys() <= {"default", "help", "required", "multiple", "metavar"})
        _require(attrs.get("default") is None)
    else:
        _require(spec["marker"] in ("literal", "lambda"))
        _require(
            attrs.keys()
            <= {"default", "show_default", "help", "required", "multiple", "metavar", "is_flag"}
        )
        if spec["marker"] == "lambda":
            _require("default" not in attrs and attrs.get("show_default") is True)
        else:
            _require("help" in attrs)


def validate(spec):
    try:
        _check(spec)
    except (TypeError, KeyError, AttributeError, OverflowError, RecursionError, IndexError) as exc:
        raise ValueError("Invalid Click declaration.") from exc


def _entry(click, req):
    from click.testing import CliRunner

    calls = []
    cmd = schema._build_command(click, req["command"], calls, json.dumps(req, ensure_ascii=False))
    # Runner.invoke consumes SystemExit(0) even when it is the symptom.
    with CliRunner().isolation(input=schema._PromptInput("")):
        try:
            value = cmd.main(args=list(req["argv"]), prog_name=cmd.name, **req["invoke"])
        except SystemExit as exc:
            return {"calls": calls, "returned": False, "exception": "SystemExit", "exit_code": exc.code}
        except click.ClickException as exc:
            return {
                "calls": calls,
                "returned": False,
                "exception": type(exc).__name__,
                "message": exc.format_message(),
            }
    return {"calls": calls, "returned": True, "value": repr(value)}


def measure(spec):
    validate(spec)
    import click

    op = spec["operation"]
    if op == "entry":
        return _entry(click, spec["request"])

    def observer(**params):
        pass

    if op == "command_name":
        # The public command decorator reads the name from a Python function.
        # Use a local function, never a reference resolved from an input string.
        observer.__name__ = spec["symbol"]
        owner = click.Group("example") if spec["child"] else click
        factory = owner.group if spec["kind"] == "group" else owner.command
        cmd = factory(observer) if spec["bare"] else factory()(observer)
        created = isinstance(cmd, click.Command)
        return {"is_command": created, "name": cmd.name if created else None}

    p = spec["param"]
    attrs = p["attrs"].copy()
    if "default" in attrs:
        attrs["default"] = schema._decode(attrs["default"])
    if op == "option_type":
        attrs["type"] = _OPTIONAL[spec["marker"]]
    if spec["marker"] == "lambda":
        # This is a fixed inert lambda. Only its representation matters.
        attrs["default"] = lambda: None
    decorated = click.option(*p["decls"], **attrs)(observer)
    cmd = click.command("example")(decorated)
    if op == "option_type":
        return {"constructed": True, "type": type(cmd.params[0].type).__name__}
    with click.Context(cmd, info_name=cmd.name) as ctx:
        page = cmd.get_help(ctx)
    if spec["marker"] == "lambda":
        # Never persist a process-specific pointer as a version difference.
        return {
            "shows_lambda": "<lambda>" in page,
            "shows_address": bool(re.search(r"0x[a-fA-F0-9]{6,24}", page)),
            "shows_dynamic": "(dynamic)" in page,
        }
    return {"output": page}

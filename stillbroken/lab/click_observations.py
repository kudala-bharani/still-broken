"""Small, repeatable observations for stateful Click API examples."""

from __future__ import annotations

import csv
import inspect
import json
import logging
import sys

from . import click_api, click_progress, click_public
from .click_syntax import require
from .literals import validate_value
from .unavailable import Unavailable


def _text(value, size):
    return type(value) is str and len(value) <= size and all(c.isprintable() or c in "\n\t" for c in value)


def _format_input(spec):
    require(spec.keys() == {"action", "function", "width", "indent", "writes"})
    require(type(spec["width"]) is int and 12 <= spec["width"] <= 160)
    require(type(spec["indent"]) is int and 1 <= spec["indent"] <= 8)
    writes = spec["writes"]
    require(type(writes) is list and 1 <= len(writes) <= 12)
    depth = 0
    for call in writes:
        require(type(call) is list and call)
        kind, *args = call
        if kind in ("write", "write_text", "write_heading", "section"):
            require(len(args) == 1 and _text(args[0], 360))
        elif kind == "write_usage":
            require(1 <= len(args) <= 3 and all(_text(s, 128) for s in args))
        elif kind == "write_dl":
            require(1 <= len(args) <= 3 and type(args[0]) is list and 1 <= len(args[0]) <= 8)
            require(all(type(n) is int and 1 <= n <= 32 for n in args[1:]))
            for row in args[0]:
                require(type(row) is list and len(row) == 2 and all(_text(s, 96) for s in row))
        else:
            require(kind in ("write_paragraph", "indentation", "end") and not args)
        if kind in ("section", "indentation"):
            depth += 1
        elif kind == "end":
            depth -= 1
        require(0 <= depth <= 3)
    require(depth == 0)


def _stream_input(spec):
    require(spec.keys() == {"action", "function", "channel", "writer", "invoke"})
    require(spec["channel"] in ("stdout", "stderr"))
    opts = spec["invoke"]
    require(type(opts) is dict and opts.keys() <= {"mix_stderr", "color"})
    require(all(type(flag) is bool for flag in opts.values()))
    writer = spec["writer"]
    require(type(writer) is dict)
    if writer.get("kind") == "csv":
        require(writer.keys() == {"kind", "delimiter", "row"})
        require(_text(writer["delimiter"], 1) and writer["delimiter"] not in ("", "\n"))
        row = writer["row"]
        require(type(row) is list and 1 <= len(row) <= 16)
        require(all(type(value) in (int, bool, float) or _text(value, 48) for value in row))
    else:
        require(writer == {"kind": "handler"} or writer == {"kind": "stream"})


def validate(spec):
    require(type(spec) is dict and spec.get("action") == "observation")
    validate_value(spec)
    require(len(json.dumps(spec, ensure_ascii=False, separators=(",", ":")).encode()) <= 4096)
    function = spec.get("function")
    if function == "progress_trace":
        click_progress.validate(spec)
    elif function == "help_format":
        _format_input(spec)
    elif function == "runner_stream":
        _stream_input(spec)
    elif function == "runner_dispatch":
        require(spec.keys() == {"action", "function", "base"})
        require(spec["base"] in ("Group", "Command"))
    elif function == "set_command_path":
        require(spec.keys() == {"action", "function", "value"})
        require(_text(spec["value"], 128) and spec["value"].isprintable())
    elif function == "raise_error":
        require(spec.keys() == {"action", "function", "error", "notes"})
        error = spec["error"]
        require(type(error) is dict and error.keys() == {"symbol", "args", "kwargs"})
        click_public.validate({"action": "public_api", "function": "exception", "display": "show", **error})
        notes = spec["notes"]
        require(type(notes) is list and len(notes) <= 6 and all(_text(note, 180) for note in notes))
    else:
        raise ValueError("Unknown Click observation.")


def _format(click, spec):
    # A positive explicit width prevents a lookup of the host terminal size.
    if not hasattr(click, "HelpFormatter"):
        raise Unavailable("Missing Click help formatter.")
    formatter = click.HelpFormatter(width=spec["width"], indent_increment=spec["indent"])
    writes = iter(spec["writes"])

    def write():
        for kind, *args in writes:
            if not hasattr(formatter, kind) and kind != "end":
                raise Unavailable("Missing Click help formatter operation.")
            if kind == "write":
                formatter.write(args[0])
            elif kind == "write_text":
                formatter.write_text(args[0])
            elif kind == "write_paragraph":
                formatter.write_paragraph()
            elif kind == "write_heading":
                formatter.write_heading(args[0])
            elif kind == "write_dl":
                formatter.write_dl([tuple(row) for row in args[0]], *args[1:])
            elif kind == "write_usage":
                formatter.write_usage(*args)
            elif kind == "section":
                with formatter.section(args[0]):
                    write()
            elif kind == "indentation":
                with formatter.indentation():
                    write()
            else:
                return

    write()
    return {"text": formatter.getvalue()}


def _stream(click, runner, spec):
    if spec["invoke"].keys() - inspect.signature(runner.invoke).parameters.keys():
        raise Unavailable("Missing CliRunner invocation option.")
    writer = spec["writer"]

    def channel():
        return sys.stdout if spec["channel"] == "stdout" else sys.stderr

    def route(before):
        with click_api._streams() as (out, err):
            saved = channel() if before else None

            def write():
                target = saved if before else channel()
                if writer["kind"] == "csv":
                    csv.writer(target, delimiter=writer["delimiter"]).writerow(writer["row"])
                elif writer["kind"] == "handler":
                    # No records, formatting, filters, logger registry or timestamps.
                    handler = logging.StreamHandler(target)
                    try:
                        handler.stream.write("probe\n")
                    finally:
                        handler.close()
                else:
                    target.write("probe\n")

            command = click.Command("probe", callback=write)
            result = runner.invoke(command, [], **spec["invoke"])
            return {
                "captured_output": result.output,
                "outer_stdout": click_api._content(out),
                "outer_stderr": click_api._content(err),
                "exit_code": result.exit_code,
                "exception": type(result.exception).__name__ if result.exception else None,
            }

    return {"bound_before_invoke": route(True), "bound_during_invoke": route(False)}


def _dispatch(click, runner, base):
    class Marker(Exception):
        pass

    def fail():
        raise Marker()

    def trace(direct):
        events = []

        class Probe(base):
            def __call__(self, *args, **kwargs):
                events.append("call")
                try:
                    return self.main(*args, **kwargs)
                except Marker:
                    events.append("caught")

            def main(self, *args, **kwargs):
                events.append("main")
                return super().main(*args, **kwargs)

        if base is click.Group:
            command = Probe("probe")
            command.add_command(click.Command("child", callback=fail))
            args = ["child"]
        else:
            command, args = Probe("probe", callback=fail), []
        if direct:
            command(args=args, prog_name="probe")
        else:
            result = runner.invoke(command, args)
            if isinstance(result.exception, Marker):
                events.append("captured_by_runner")
            elif result.exception:
                raise result.exception
        return events

    with click_api._streams():
        return {"direct": trace(True), "runner": trace(False)}


def _raise(click, runner, spec):
    error = spec["error"]
    _, name = click_public._require_symbol(click, error["symbol"])
    exc = click_public._make(click, name, error["args"], error["kwargs"])
    for note in spec["notes"]:
        if not hasattr(exc, "add_note"):
            raise Unavailable("This Python version lacks exception notes.")
        exc.add_note(note)

    def fail():
        raise exc

    result = runner.invoke(click.Command("probe", callback=fail), [])
    return {
        "exit_code": result.exit_code,
        "output": result.output,
        "exception": type(result.exception).__name__ if result.exception else None,
    }


def measure(spec):
    validate(spec)
    import click
    from click.testing import CliRunner

    function = spec["function"]
    if function == "progress_trace":
        return click_progress.measure(click, spec)
    if function == "help_format":
        return _format(click, spec)
    if function == "set_command_path":
        ctx = click.Context(click.Command("probe"))
        if not hasattr(ctx, "command_path"):
            raise Unavailable("This Click release lacks Context.command_path.")
        ctx.command_path = spec["value"]
        return {"command_path": ctx.command_path}
    if function == "runner_stream":
        return _stream(click, CliRunner(), spec)
    if function == "runner_dispatch":
        return _dispatch(click, CliRunner(), click.Group if spec["base"] == "Group" else click.Command)
    return _raise(click, CliRunner(), spec)


def infer(text):
    from .click_observation_read import candidates

    if type(text) is not str or not 1 <= len(text) <= 32000 or "\0" in text:
        return []
    cases = {}
    for case in candidates(text):
        spec = case["spec"]
        try:
            if spec["action"] == "public_api":
                click_public.validate(spec)
            else:
                validate(spec)
        except (ValueError, TypeError, OverflowError, RecursionError, KeyError):
            continue
        evidence = case["evidence"]
        if (
            not evidence
            or sum(map(len, evidence)) > 1536
            or any(not e.strip() or e not in text for e in evidence)
        ):
            continue
        cases.setdefault(json.dumps(spec, sort_keys=True), case)
        if len(cases) == 4:
            break
    return list(cases.values())

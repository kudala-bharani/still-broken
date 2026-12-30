"""Bounded progress-bar traces using real Click and a deterministic display clock."""

from __future__ import annotations

import ast
import inspect
import io
import re
import time

from . import click_public
from .click_syntax import require
from .unavailable import Unavailable

_MAX_ITEMS = 128


def validate(spec):
    require(spec.keys() == {"action", "function", "length", "items", "steps", "options"})
    size, length, steps = spec["items"], spec["length"], spec["steps"]
    require(size is None or type(size) is int and 0 <= size <= _MAX_ITEMS)
    require(length is not None or size is not None)
    require(length is None or type(length) is int and 0 <= length <= 1024)
    require(type(steps) is list and len(steps) <= 32)
    for step in steps:
        if step in ("next", "iterate"):
            require(size is not None and (step != "iterate" or len(steps) == 1))
        else:
            require(step is None or type(step) is int and 0 <= step <= 1024)
    # Validate the option vocabulary independently of the workload. This
    # probe also accepts an empty workload but never a host-derived width.
    click_public.validate(
        {
            "action": "public_api",
            "function": "progress",
            "options": spec["options"],
            "length": 1,
            "updates": [],
        }
    )


class _Clock:
    """No real sleeps or wall times. Early Click releases also format ETA in UTC."""

    now = 0.0
    gmtime = staticmethod(time.gmtime)
    strftime = staticmethod(time.strftime)

    def time(self):
        return self.now


class _Display(io.StringIO):
    def isatty(self):
        return True


def _trace(click, spec, clock, *, terminal, delay):
    file = _Display() if terminal else io.StringIO()
    options = dict(spec["options"])
    if spec["length"] is not None:
        options["length"] = spec["length"]
    inputs = [] if spec["items"] is None else [range(spec["items"])]
    bar = click.progressbar(*inputs, file=file, **options)
    manual = any(step not in ("next", "iterate") for step in spec["steps"])
    if not hasattr(bar, "pos") or (manual and not hasattr(bar, "update")):
        raise Unavailable("Missing Click progress counter.")
    positions = []
    state = {}
    phase = "entry"
    try:
        with bar:
            state["on_entry"] = file.getvalue()
            for step in spec["steps"]:
                if step == "iterate":
                    phase = "iteration"
                    for _ in bar:
                        positions.append(bar.pos)
                        clock.now += delay
                else:
                    clock.now += delay
                    if step == "next":
                        phase = "next"
                        next(bar)
                    else:
                        phase = "update"
                        if step is None:
                            bar.update()
                        else:
                            bar.update(step)
                    positions.append(bar.pos)
                    if terminal and not state["on_entry"] and len(positions) == 1:
                        state["after_first_step"] = file.getvalue()
            phase = "exit"
        state["on_exit_position"] = bar.pos
    except (StopIteration, TypeError, ZeroDivisionError, RuntimeError) as exc:
        state["exception"] = type(exc).__name__
        state["phase"] = phase
    if terminal:
        if len(positions) <= 12:
            state["positions"] = positions
        else:
            state.update(count=len(positions), first_positions=positions[:3], last_positions=positions[-3:])
    else:
        # Old versions can repeat a label for every step. Keep receipts small.
        shown = file.getvalue()
        state["output_length"] = len(shown)
        state["output" if len(shown) <= 192 else "output_prefix"] = shown[:192]
    return state


def measure(click, spec):
    from click import _termui_impl

    if not hasattr(_termui_impl, "time") or not hasattr(click, "progressbar"):
        raise Unavailable("Missing Click progress API.")
    if spec["options"].keys() - inspect.signature(click.progressbar).parameters.keys():
        raise Unavailable("Missing Click progress option.")
    # Swap only the progress module's time reference, never the system clock
    # or time.time. The single-example worker restores it even on failures.
    original = _termui_impl.time
    try:
        traces = {}
        for name, terminal, delay in (
            ("immediate", True, 0.0),
            ("paced", True, 2.0),
            ("redirected", False, 2.0),
        ):
            clock = _Clock()
            _termui_impl.time = clock
            traces[name] = _trace(click, spec, clock, terminal=terminal, delay=delay)
        return traces
    finally:
        _termui_impl.time = original


def _sequence(reader, node):
    if isinstance(node, ast.Call):
        require(isinstance(node.func, ast.Name) and node.func.id == "range" and reader.unbound("range"))
        args, opts = reader.arguments(node)
        require(1 <= len(args) <= 3 and not opts and all(type(arg) is int for arg in args))
        values = range(*args)
    else:
        values = reader.data(node)
        require(type(values) in (tuple, list))
    require(len(values) <= _MAX_ITEMS)
    return values


def _idle(statement, reader, variable, value):
    if isinstance(statement, ast.Pass):
        return True
    if not isinstance(statement, ast.Expr):
        return False
    expr = statement.value
    if isinstance(expr, ast.Constant) and expr.value is Ellipsis:
        return True
    if isinstance(expr, ast.Call) and reader.symbol(expr.func) == "time.sleep":
        require(len(expr.args) == 1 and not expr.keywords)
        arg = expr.args[0]
        seconds = value if isinstance(arg, ast.Name) and arg.id == variable else reader.data(arg)
        require(type(seconds) in (int, float) and 0 <= seconds <= 3600)
        return True
    return False


def _steps(reader, block, key, abstract):
    steps = []

    def collect(statement, variable=None, value=None):
        if _idle(statement, reader, variable, value):
            return
        require(isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Call))
        call = statement.value
        if isinstance(call.func, ast.Name):
            require(call.func.id == "next" and reader.unbound("next"))
            require(len(call.args) == 1 and not call.keywords)
            require(isinstance(call.args[0], ast.Name) and call.args[0].id == key)
            steps.append("next")
        else:
            require(isinstance(call.func, ast.Attribute) and call.func.attr == "update")
            require(isinstance(call.func.value, ast.Name) and call.func.value.id == key)
            require(len(call.args) + len(call.keywords) <= 1)
            require(all(k.arg == "n_steps" for k in call.keywords))
            if call.args or call.keywords:
                arg = call.args[0] if call.args else call.keywords[0].value
                n = value if isinstance(arg, ast.Name) and arg.id == variable else reader.data(arg)
                require(type(n) is int)
                steps.append(n)
            else:
                steps.append(None)
        require(len(steps) <= 32)

    for stmt in block.body:
        if not isinstance(stmt, ast.For):
            collect(stmt)
            continue
        require(not stmt.orelse and isinstance(stmt.target, ast.Name))
        name = stmt.target.id
        require(name != key and reader.unbound(name))
        if isinstance(stmt.iter, ast.Name) and stmt.iter.id == key:
            for inner in stmt.body:
                if _idle(inner, reader, name, 0):
                    continue
                # An unresolved element's field is only a workload placeholder.
                require(abstract and isinstance(inner, ast.Expr) and isinstance(inner.value, ast.Attribute))
                ref = inner.value
                require(
                    isinstance(ref.value, ast.Name)
                    and ref.value.id == name
                    and not ref.attr.startswith("_")
                )
            steps.append("iterate")
        else:
            values = _sequence(reader, stmt.iter)
            require(1 <= len(values) <= 32)
            for value in values:
                for inner in stmt.body:
                    collect(inner, name, value)
    require(not abstract or steps == ["iterate"])
    return steps


def read(reader, text):
    require(reader.body and isinstance(reader.body[-1], ast.With))
    block = reader.body[-1]
    require(len(block.items) == 1)
    item = block.items[0]
    *bindings, _ = reader.body
    call = item.context_expr
    ref = item.optional_vars
    if isinstance(call, ast.Name):
        # A separately constructed bar must have one unambiguous binding
        # immediately before the with block. No operations may intervene.
        require(bindings)
        bind = bindings.pop()
        require(
            isinstance(bind, ast.Assign)
            and len(bind.targets) == 1
            and isinstance(bind.targets[0], ast.Name)
        )
        require(bind.targets[0].id == call.id and reader.unbound(call.id))
        ref = ref or call
        call = bind.value
    require(isinstance(ref, ast.Name))
    key = ref.id
    for stmt in bindings:
        reader.bind(stmt)
    require(not reader.objects and reader.unbound(key) and key not in ("range", "next"))
    if isinstance(item.context_expr, ast.Name):
        require(reader.unbound(item.context_expr.id))
    require(
        isinstance(call, ast.Call) and reader.symbol(call.func) in ("progressbar", "termui.progressbar")
    )
    require(len(call.args) <= 1 and len(call.keywords) <= 10)
    options = {k.arg: k.value for k in call.keywords}
    require(None not in options and len(options) == len(call.keywords))
    require(not (call.args and "iterable" in options))
    sequence = call.args[0] if call.args else options.pop("iterable", None)
    opts = {name: reader.data(arg) for name, arg in options.items()}
    length = opts.pop("length", None)
    abstract = isinstance(sequence, ast.Name) and reader.unbound(sequence.id)
    if abstract:
        # Only an explicitly stated phase question is independent of the
        # contents and length of an unspecified iterable.
        require(length is None and "label" not in opts)
        claim = next(
            (
                line.strip()
                for line in text.splitlines()
                if len(line) <= 500
                and re.search(r"(?i)\b(?:loop|iteration|iterator)\b", line)
                and re.search(r"(?i)\b(?:before|after|end|start|enters?|last|first|beginning)\b", line)
                and re.search(r"(?i)\b(?:advance|update|increment|complete|finish)\w*\b", line)
            ),
            None,
        )
        require(claim)
        size = 2
    else:
        size = len(_sequence(reader, sequence)) if sequence is not None else None
    steps = _steps(reader, block, key, abstract)
    note = "Uses two neutral items for the unspecified iterable. " if abstract else ""
    if sequence is not None and not abstract:
        note += "Uses indices matching the stated item count. "
    limit = note + (
        "Records positions on entering loop bodies or after explicit steps. Memory streams simulate a terminal and redirection. "
        "The clock advances by zero or two seconds per step. No application work or sleeps run."
    )
    proposal = reader.case(
        "progress_trace",
        "Trace progress positions and display output",
        limit,
        items=size,
        length=length,
        steps=steps,
        options=opts,
    )
    if abstract:
        proposal["evidence"].insert(0, claim)
    return proposal

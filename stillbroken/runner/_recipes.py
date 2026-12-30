"""Reviewed operations. Each measurement is a standalone function for the test export.

The worker calls these functions directly. It never compiles or interprets a snippet.
Keep imports inside the functions so the API process needs no application packages.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass


def named_field(field, method, kind):
    from jsonpath_ng import parse

    data = {"list": [field], "string": field, "dict": {field: 1}}[kind]
    path = parse(repr(field))
    if method == "update":
        return repr(path.update(data, 2))
    return repr(path.filter(lambda value: True, data))


def negative_index(size, index):
    from jsonpath_ng import parse

    matches = parse(f"[{index}]").find(list(range(size)))
    return repr([match.value for match in matches])


def full_path(field, as_keys):
    from jsonpath_ng import parse

    data = {"items": [{field: "first"}, {field: "second"}]}
    matches = parse(f"$.items[*].{field!r}").find(data)
    if as_keys:
        mapped = {m.full_path: m.value for m in matches}
        return repr(list(mapped.values()))
    return repr([m.value for m in matches])


def boolean_flag(name, typed, supplied):
    import click
    from click.testing import CliRunner

    flag = "--" + name
    settings = {"type": click.BOOL} if typed else {}

    @click.command()
    @click.option(flag, "value", is_flag=True, default=False, **settings)
    def cli(value):
        click.echo(value)

    result = CliRunner().invoke(cli, [flag] if supplied else [])
    if result.exit_code:
        raise RuntimeError(result.output) from result.exception
    return result.output.strip()


def optional_value(name, kind, args):
    import click
    from click.testing import CliRunner

    default, flag = (0, 1) if kind == "integer" else ("Default", "Flag")

    @click.command()
    @click.option("--" + name, "value", is_flag=False, flag_value=flag, default=default)
    def cli(value):
        click.echo(value)

    result = CliRunner().invoke(cli, args)
    if result.exit_code == 2 and "requires an argument" in result.output:
        return result.output.strip().splitlines()[-1]
    if result.exit_code:
        raise RuntimeError(result.output) from result.exception
    return result.output.strip()


def float_range(low, high, text):
    import click

    value = click.FloatRange(low, high, clamp=True).convert(text, None, None)
    return f"{value!r} ({type(value).__name__})"


def captured_output(exit_code, stream):
    import sys
    import click
    from click.testing import CliRunner

    @click.command()
    def cli():
        print("test", file=sys.stderr if stream == "stderr" else sys.stdout)
        sys.exit(exit_code)

    result = CliRunner().invoke(cli)
    if result.exit_code != exit_code or not isinstance(result.exception, SystemExit):
        raise RuntimeError("Unexpected command exit") from result.exception
    return repr(result.output.strip())


def parameter_source(name, supplied, inside_conversion):
    import click
    from click.testing import CliRunner

    class Source(click.ParamType):
        name = "source"

        def convert(self, value, param, ctx):
            source = ctx.get_parameter_source(param.name)
            return getattr(source, "name", "None")

    @click.command()
    @click.option("--" + name, "value", type=Source(), default="fallback")
    @click.pass_context
    def cli(ctx, value):
        source = ctx.get_parameter_source("value")
        click.echo(value if inside_conversion else getattr(source, "name", "None"))

    args = ["--" + name, "explicit"] if supplied else []
    result = CliRunner().invoke(cli, args)
    if result.exit_code:
        raise RuntimeError(result.output) from result.exception
    return result.output.strip()


def sample_count(size, count, kind):
    from pydash import sample_size

    data = tuple(range(size)) if kind == "tuple" else list(range(size))
    result = sample_size(data) if count is None else sample_size(data, count)
    return str(len(result))


def range_index(start, stop, step, target, offset, use_list):
    from pydash import index_of

    data = range(start, stop, step)
    if use_list:
        data = list(data)
    if offset is None:
        return str(index_of(data, target))
    return str(index_of(data, target, from_index=offset))


@dataclass(frozen=True, slots=True)
class Check:
    id: str
    label: str
    function: Callable[..., str]
    args: tuple
    expected: str
    kind: str = "symptom"
    # A known exception from the reported operation is a valid observation.
    # Unexpected exceptions are operational errors, not successful reproductions.
    exception: tuple[type[Exception], str] | None = None


def _named(field, operations, inputs):
    methods = ["update", "filter"] if operations == "both" else [operations]
    kinds = ["list", "string"] if inputs == "both" else [inputs]
    for method in methods:
        for kind in kinds:
            expected = repr([field] if kind == "list" else field)
            fragment = "indices must be integers" if kind == "list" or method == "filter" else "item assignment"
            yield Check(f"{method}-{kind}", f"{method.title()} a {kind}", named_field,
                        (field, method, kind), expected, exception=(TypeError, fragment))
    for method in methods:
        expected = repr({field: 2} if method == "update" else {})
        yield Check(f"{method}-dict", f"{method.title()} a dictionary", named_field,
                    (field, method, "dict"), expected, "control")


def _negative(size, index):
    expected = [size + index] if -size <= index else []
    yield Check("negative", f"Index [{index}]", negative_index, (size, index), repr(expected),
                exception=(IndexError, "list index out of range") if not expected else None)
    for key, label, idx, value in (
        ("first", "First item", 0, [0]), ("last", "Last item", -1, [size - 1]),
        ("past-end", "Past the final item", size, []),
    ):
        yield Check(key, label, negative_index, (size, idx), repr(value), "control")


def _paths(field):
    expected = repr(["first", "second"])
    yield Check("key", "Use full paths as keys", full_path, (field, True), expected,
                exception=(AttributeError, "has no attribute 'index'"))
    yield Check("values", "Read values directly", full_path, (field, False), expected, "control")


def _boolean(name, typed):
    yield Check("supplied", f"Pass --{name}", boolean_flag, (name, typed, True), "True")
    yield Check("omitted", f"Omit --{name}", boolean_flag, (name, typed, False), "False", "control")
    if typed:
        yield Check("inferred", "Let Click infer the type", boolean_flag, (name, False, True), "True", "control")


def _optional(name, kind):
    flag = "--" + name
    omitted, bare, explicit = ("0", "1", "77") if kind == "integer" else ("Default", "Flag", "Ada")
    yield Check("bare", f"Pass {flag} alone", optional_value, (name, kind, [flag]), bare)
    yield Check("omitted", f"Omit {flag}", optional_value, (name, kind, []), omitted, "control")
    yield Check("explicit", f"Pass {flag} {explicit}", optional_value,
                (name, kind, [flag, explicit]), explicit, "control")


def _clamp(minimum, maximum):
    for key, label, endpoint, value in (
        ("upper", "Above upper limit", maximum, maximum + 1.5),
        ("lower", "Below lower limit", minimum, minimum - 2.5),
    ):
        yield Check(key, label, float_range, (minimum, maximum, str(value)), f"{float(endpoint)!r} (float)")
    mid = (minimum + maximum) / 2
    yield Check("middle", "Inside the range", float_range, (minimum, maximum, str(mid)),
                f"{mid!r} (float)", "control")


def _output(exit_code):
    yield Check("stderr", "Capture stderr", captured_output, (exit_code, "stderr"), "'test'")
    yield Check("stdout", "Capture stdout", captured_output, (exit_code, "stdout"), "'test'", "control")


def _sources(name):
    for supplied, expected in [(False, "DEFAULT"), (True, "COMMANDLINE")]:
        key = "supplied" if supplied else "default"
        label = "Explicit value" if supplied else "Default value"
        yield Check(key, label + " during conversion", parameter_source, (name, supplied, True), expected)
    yield Check("callback", "Explicit value in callback", parameter_source,
                (name, True, False), "COMMANDLINE", "control")


def _samples(size, count):
    for kind in ("list", "tuple"):
        yield Check(kind, f"Sample a {kind}", sample_count, (size, count, kind), str(min(size, count)))
    yield Check("omitted", "Omit sample count", sample_count, (size, None, "list"), "1", "control")
    yield Check("empty", "Sample an empty list", sample_count, (0, count, "list"), "0", "control")


def _range(start, stop, step, target, from_index):
    items = list(range(start, stop, step))
    for use_list in (False, True):
        for offset in (None, from_index):
            try:
                expected = str(items.index(target, offset or 0))
            except ValueError:
                expected = "-1"
            variant = "list" if use_list else "range"
            key = "base" if offset is None else "offset"
            label = f"Search a {variant}" + ("" if offset is None else f" from index {offset}")
            yield Check(f"{variant}-{key}", label, range_index,
                        (start, stop, step, target, offset, use_list), expected,
                        "control" if use_list else "symptom",
                        None if use_list else (TypeError, "range.index()"))


def checks(probe_id: str, params: dict) -> tuple[Check, ...]:
    recipes = {
        "jsonpath-nonmapping": _named,
        "jsonpath-negative-index": _negative,
        "jsonpath-full-path": _paths,
        "click-typed-flag": _boolean,
        "click-optional-value": _optional,
        "click-float-clamp": _clamp,
        "click-exit-stderr": _output,
        "click-parameter-source": _sources,
        "pydash-sample-size": _samples,
        "pydash-range-index": _range,
    }
    return tuple(recipes[probe_id](**params))

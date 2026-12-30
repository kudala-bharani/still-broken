"""Regression probes for realistic command reports and legacy Click APIs."""

from __future__ import annotations

import copy
import json
import unittest

from stillbroken.lab.click_cases import infer, validate
from stillbroken.lab.engine import run
from stillbroken.lab.pins import PINS
from stillbroken.runner._pins import wheel_dir


def fence(code, language="python"):
    marker = chr(96) * 3
    return f"{marker}{language}\n{code.strip()}\n{marker}\n"


_FIXTURE = """import pytest
from click.testing import CliRunner
import click as c

@pytest.fixture(scope="function")
def harness(request):
    return CliRunner()

def test_colors(harness):
    @c.command()
    @c.argument("colors", nargs=-1, default=["red"])
    def command(colors):
        for value in colors:
            c.echo(value)
    harness.invoke(command, ["--"])
"""

_DEFAULT = """@click.command()
@click.option("--grade", default=False)
def run(grade):
    for k,v in locals().items():
        print(k, v, type(v))
run()
"""

_STANDALONE = """@click.command()
@click.option("--rate", required=True, default="ten")
def cli(rate):
    return rate

if __name__ == "__main__":
    n = cli()
    print(n)
"""

_CALLBACK = """import click
def validate_first(ctx, param, value):
    return value
def check_second(ctx, param, value):
    if value < ctx.params['first']:
        raise click.BadParameter("This must not run")
    return value

@click.command()
@click.option("--first", type=int, callback=validate_first)
@click.option("--second", type=int, callback=check_second)
def cli(first, second):
    print(first,second)

cli(auto_envvar_prefix='TEST')
"""

_CLASS_FLAGS = """import click
class ModeOne:
    pass
class ModeTwo:
    pass

@click.command()
@click.option("--first", "mode", default=True, flag_value=ModeOne)
@click.option("--second", "mode", flag_value=ModeTwo)
def cli(mode):
    print(type(mode))
cli()
"""

_ORPHAN = """@subgroup.command("paint")
@click.argument("SHADE-NAME", metavar="HUE")
@click.pass_obj
def paint(obj, shade_name):"""

_DEFAULT_CHILD = """@click.group(invoke_without_command=True)
@click.pass_context
def parent(ctx):
    if ctx.invoked_subcommand is None:
        ctx.invoke(ctx.command.commands["child"])

@parent.command()
@click.option("--n", type=int, default="8")
def child(n):
    print(n)
parent()
"""

_FORWARD = """@click.group()
def top(): pass
@top.command()
def first(**kwargs): print(kwargs)
@top.command()
@click.option("-p")
@click.pass_context
def second(ctx, **kwargs):
    ctx.forward(first)
@top.command()
@click.pass_context
def third(ctx, **kwargs):
    ctx.forward(second)
top()
"""

_FALLBACK = """@click.command(context_settings=dict(ignore_unknown_options=True))
@click.option("--known")
def cli(known):
    application.start()
cli()
"""

_ENUM = """from enum import Enum
class Mode(str, Enum):
    DEFAULT = "default"
    ON = "on"
    def __str__(self):
        return self.value
@click.command()
@click.option("-m","--mode",type=click.Choice(list(Mode)))
def run(mode): print(mode)
run()
"""

_EXPLICIT = """import click
opt = click.Option(["--pair"], default=(1,2), multiple=True)
ctx = click.Context(click.Command("demo"))
print(opt.type)
answer = opt.get_default(ctx)
"""


class CommandReports(unittest.TestCase):
    def read(self, text, count=1):
        items = infer(text)
        self.assertEqual(len(items), count, items)
        for case in items:
            self.assertTrue(all(e and e in text for e in case["evidence"]))
            self.assertLessEqual(sum(map(len, case["evidence"])), 1536)
            self.assertNotEqual(case["spec"]["action"], "api")
            validate(json.loads(json.dumps(case["spec"])))
        return [case["spec"] for case in items]

    def test_test_fixture_is_scoped_and_literal(self):
        (spec,) = self.read(fence(_FIXTURE))
        self.assertEqual(spec["argv"], ["--"])
        self.assertIn("@pytest.fixture", str(infer(_FIXTURE)[0]["evidence"]))
        self.read(_FIXTURE.replace("return CliRunner()", "return custom()"), 0)
        self.read(_FIXTURE.replace("test_colors(harness)", "test_colors(other)"), 0)
        self.read(_FIXTURE.replace("harness.invoke", "harness = other\n    harness.invoke"), 0)
        self.read(_FIXTURE.replace("    return CliRunner()", "    prepare()\n    return CliRunner()"), 0)

    def test_false_branch_or_missing_launcher_not_grounded(self):
        self.read(_DEFAULT, 0)
        self.read(
            fence(_DEFAULT.replace("run()\n", 'if __name__ != "__main__": run()\n'))
            + "$ python example.py --grade 1",
            0,
        )
        self.read(fence(_DEFAULT) + fence("# python sample.py", "python"), 0)
        self.read(fence(_DEFAULT) + fence("# python sample.py", "console"))
        self.read(fence(_DEFAULT) + "$ PYTHONIOENCODING=ascii python sample.py", 0)

    def test_workaround_cannot_erase_a_confirmed_failure(self):
        original = fence(
            '@click.command()\n@click.argument("token",default=None)\ndef run(token): print(token)'
        )
        witness = "λ py sample.py\nUsage: sample.py [OPTIONS] TOKEN\nError: Missing argument 'TOKEN'."
        replacement = fence(
            '@click.command()\n@click.argument("token",default=pick())\ndef run(token): print(token)'
        )
        (spec,) = self.read(original + witness + "\n### Workaround\n" + replacement)
        self.assertEqual(spec["argv"], [])
        self.assertIsNone(spec["command"]["params"][0]["attrs"]["default"])

    def test_implicit_entrypoint_has_to_match_a_shown_flag(self):
        code = fence('@click.command()\n@click.option("-a","--amount")\ndef run(amount): print(amount)')
        (spec,) = self.read(code + "> python test.py -amount")
        self.assertEqual(spec["argv"], ["-amount"])
        self.read(code + "> python test.py -wrong", 0)
        self.read(code + "> python test.py -amount\n> python other.py -a", 0)

    def test_unsupported_code_can_never_run_or_supply_data_to_a_parser(self):
        line = "$ ./bin/invoke --known apple --bad\nUsage: invoke [OPTIONS]\nError: Got unexpected extra argument (--bad)"
        (spec,) = self.read(fence(_FALLBACK) + line)
        self.assertEqual(spec["action"], "parse")
        self.assertNotIn("application", json.dumps(spec))
        self.read(fence(_FALLBACK) + line.splitlines()[0], 0)
        self.read(fence(_FALLBACK) + line.replace("Usage: invoke", "Usage: other"), 0)
        self.read(fence(_FALLBACK.replace('"--known"', '"--known", type=click.Path()')) + line, 0)

    def test_orphan_with_missing_body_needs_a_full_usage_witness(self):
        page = "Usage: app sub paint [OPTIONS] HUE\nError: Missing argument 'SHADE-NAME'."
        report = fence(_ORPHAN)
        self.read(report + page, 0)
        (spec,) = self.read(report + "When invoked without arguments:\n" + page)
        self.assertEqual(spec["argv"], ["sub", "paint"])
        self.read(report + "When invoked without arguments:\n" + page.replace("paint", "erase"), 0)
        self.read(report + "(shell)name@host:~/work$ app sub paint\n" + page)
        self.read(report + "(shell)name@host:~/work$ other sub paint\n" + page, 0)

    def test_standalone_transition_isolated_only_for_explicit_data(self):
        report = fence(_STANDALONE) + "The print never executed!"
        (spec,) = self.read(report)
        self.assertEqual(spec["action"], "main")
        self.read(fence(_STANDALONE), 0)
        self.read(report.replace("n = cli()", "n = cli(args)"), 0)
        self.read(report.replace("print(n)", "print(other)"), 0)
        self.read(report.replace('default="ten"', "prompt=True"), 0)
        self.read(report.replace("return rate", "return transform(rate)"), 0)

    def test_independent_parameter_complaint_requires_the_matching_target(self):
        source = fence('@click.command()\n@click.option("/d","/data")\ndef upload(data): print(data)')
        failure = "TypeError: upload() got an unexpected keyword argument 'd'"
        (spec,) = self.read(source + failure)
        self.assertEqual(spec["callback_key"], "data")
        self.read(source + failure.replace("upload()", "other()"), 0)
        self.read(source + failure.replace("'d'", "'unrelated'"), 0)
        self.read(_EXPLICIT)
        self.read(_EXPLICIT.replace("answer =", "opt.default=3\nanswer ="), 0)
        self.read(_EXPLICIT.replace("get_default(ctx)", "get_default(other)"), 0)

    def test_marker_substitutions_require_empty_classes_and_explicit_type_output(self):
        terminal = fence("# python sample.py", "shell-session")
        (spec,) = self.read(fence(_CLASS_FLAGS) + terminal)
        self.assertNotIn("ModeOne", json.dumps(spec))
        self.assertIn("marker", infer(fence(_CLASS_FLAGS) + terminal)[0]["limit"])
        for replacement in (
            "class ModeOne(Base):",
            "@custom\nclass ModeOne:",
            "class ModeOne:\n    def method(self): pass",
        ):
            self.read(fence(_CLASS_FLAGS.replace("class ModeOne:", replacement)) + terminal, 0)
        self.read(fence(_CLASS_FLAGS.replace("print(type(mode))", "print(mode)")) + terminal, 0)
        self.read(fence(_CLASS_FLAGS.replace("    pass", "    field=3")) + terminal, 0)
        spec["command"]["params"][0]["class_flag"] = "unknown"
        with self.assertRaises(ValueError):
            validate(spec)

    def test_callback_trace_uses_only_verified_returns(self):
        line = "export TEST_FIRST=1\npython app.py --second 2"
        (spec,) = self.read(fence(_CALLBACK) + line)
        self.assertEqual(spec["invoke"]["env"], {"TEST_FIRST": "1"})
        self.assertNotIn("This must not run", json.dumps(spec))
        for custom in ("return adjust(value)", "return another_value", "change_state()"):
            self.read(fence(_CALLBACK.replace("return value", custom)) + line, 0)
        spec["command"]["params"][0]["observe"]["returns"] = "callback"
        with self.assertRaises(ValueError):
            validate(spec)

    def test_declared_group_paths_are_acyclic(self):
        (spec,) = self.read(fence(_FORWARD) + "$ top third")
        self.assertTrue(spec["command"]["commands"][2]["dispatch"]["forward"])
        cycle = copy.deepcopy(spec)
        cycle["command"]["commands"][1]["dispatch"]["target"] = "third"
        with self.assertRaises(ValueError):
            validate(cycle)
        self.read(fence(_FORWARD.replace("first(**kwargs)", "first(arg)")) + "$ top third", 0)
        (spec,) = self.read(fence(_DEFAULT_CHILD) + "$ parent")
        self.assertEqual(spec["command"]["default_child"], "child")
        self.read(fence(_DEFAULT_CHILD.replace('commands["child"]', "commands[get()]")) + "$ parent", 0)
        self.read(fence(_DEFAULT_CHILD.replace('commands["child"]', 'commands["unknown"]')) + "$ parent", 0)

    def test_string_enum_does_not_accept_behavioural_methods(self):
        tick = chr(96)
        call = f"Running this script with {tick}-m on{tick} fails."
        (spec,) = self.read(fence(_ENUM) + call)
        self.assertTrue(spec["command"]["params"][0]["attrs"]["type"]["value_string"])
        self.read(fence(_ENUM.replace("self.value", "self.value.lower()")) + call, 0)
        self.read(fence(_ENUM.replace("return self.value", "log()\n        return self.value")) + call, 0)

    def test_feature_proposals_and_host_configuration_are_not_replays(self):
        example = fence(_DEFAULT) + "$ python example.py --help"
        for title, description in [
            ("Use a library for spelling suggestions", "Sample implementation"),
            ("Print selected options first", "I would like the defaults sorted."),
            ("Help users decide what to set", "Help should inform them."),
            ("Test logging output", "The logger is missing."),
        ]:
            self.read(title + "\n" + description + "\n" + example, 0)

    def test_repeated_help_uses_physically_local_declarations(self):
        source = fence(
            '@click.command()\n@click.option("--target",help="Help text")\ndef cli(target):pass\ncli()'
        )
        page = "Usage: run.py [OPTIONS]\nOptions:\n  --target TEXT  Message\n  --help Show help\n"
        a, b = self.read(
            "Newline wrapping\n" + source + page + source.replace("Help text", r"Help\ntext") + page, 2
        )
        self.assertEqual(a["command"]["params"][0]["attrs"]["help"], "Help\ntext")
        self.assertEqual(b["command"]["params"][0]["attrs"]["help"], "Help text")


@unittest.skipUnless(
    all(
        (wheel_dir() / PINS["click"][version]["filename"]).is_file()
        for version in ("3.3", "6.7", "7.0", "7.1.2", "8.0.0", "8.1.7", "8.5.1")
    ),
    "Fetch historical Click wheels to exercise the worker.",
)
class HistoricalCommandTests(unittest.TestCase):
    def readings(self, report, versions):
        candidate = infer(report)[0]
        matrix = run("click", candidate["spec"], versions)
        self.assertEqual(matrix["observed"], len(versions), matrix["releases"])
        return [row["result"] for row in matrix["releases"]]

    def test_old_shell_label_and_merged_stream(self):
        source = fence('@click.command()\ndef cli(): click.echo("message",err=True)\ncli()')
        old, new = self.readings(source + "$ python shown.py", ["3.3", "8.5.1"])
        self.assertEqual(old["value"]["output"], "message\n")
        self.assertEqual(old["value"]["calls"][0]["command"], "shown.py")
        self.assertNotIn("stderr", old["value"])
        self.assertEqual(new["value"]["stderr"], "message\n")

    def test_legacy_metavar_and_help_context(self):
        report = (
            fence(_ORPHAN)
            + "$ app paint\nUsage: app paint [OPTIONS] HUE\nError: Missing argument 'SHADE-NAME'."
        )
        before, after = self.readings(report, ["3.3", "7.0"])
        self.assertIn("SHADE-NAME", before["value"]["output"])
        self.assertNotIn("SHADE-NAME", after["value"]["output"])
        direct = fence(_DEFAULT) + "Usage: demo [OPTIONS]\nOptions:\n  --grade TEXT\n  --help"
        (page,) = self.readings(direct, ["3.3"])
        self.assertIn("Usage: demo", page["value"]["output"])

    def test_flag_class_and_boolean_default_cross_release(self):
        for source, key, before, after in [
            (_CLASS_FLAGS, "types", {"mode": "type"}, {"mode": "str"}),
            (_DEFAULT, "params", "{'grade': False}", "{'grade': 'False'}"),
        ]:
            a, b = self.readings(fence(source) + "$ python sample.py", ["7.1.2", "8.0.0"])
            self.assertEqual(a["value"]["calls"][0][key], before)
            self.assertEqual(b["value"]["calls"][0][key], after)

    def test_class_default_measurements_never_record_process_addresses(self):
        items = self.readings(fence(_CLASS_FLAGS) + "$ python sample.py", ["8.3.0", "8.3.1"])
        for item in items:
            call = item["value"]["calls"][0]
            self.assertEqual(set(call), {"command", "types"})
            self.assertNotIn("0x", json.dumps(item))

    def test_caller_control_flow_and_type_detection(self):
        report = fence(_STANDALONE) + "The print never executed."
        for item in self.readings(report, ["3.3", "8.5.1"]):
            self.assertEqual(item["value"]["exit_code"], 0)
            self.assertFalse(item["value"]["returned"])
        for item in self.readings(
            report.replace("n = cli()", "n = cli(standalone_mode=False)"), ["3.3", "8.5.1"]
        ):
            self.assertEqual(item["value"]["value"], "'ten'")
        a, b = self.readings(_EXPLICIT, ["7.1.2", "8.0.0"])
        self.assertEqual(a["value"]["stage"], "get_default")
        self.assertEqual(b["value"]["value"], "(1, 2)")

    def test_option_callback_order_depends_on_argv(self):
        env = fence(_CALLBACK) + "$ TEST_FIRST=1 python app.py --second 2"
        both = fence(_CALLBACK) + "$ python app.py --first 1 --second 2"
        for item in self.readings(env, ["6.7", "8.5.1"]):
            trace = item["value"]["calls"][0]["callback_trace"]
            self.assertEqual([r["name"] for r in trace], ["second", "first"])
            self.assertEqual(trace[0]["available"], [])
        for item in self.readings(both, ["6.7", "8.5.1"]):
            trace = item["value"]["calls"][0]["callback_trace"]
            self.assertEqual(trace[1]["available"], ["first"])

    def test_group_return_in_standalone_mode_disabled(self):
        code = """import click
import sys
@click.group(invoke_without_command=True)
def tool():
    return 42
if __name__ == "__main__":
    print(tool(sys.argv[1:], standalone_mode=False))
"""
        sample = "Group return value ignored\n" + fence(code) + "$ python run.py"
        older, middle, newer = self.readings(sample, ["7.1.2", "8.0.0", "8.5.1"])
        self.assertEqual([v["value"]["value"] for v in (older, middle, newer)], ["42", "None", "42"])
        self.assertEqual(infer(sample.replace("return 42", "return compute()")), [])
        self.assertEqual(infer(sample.replace("sys.argv[1:]", "build_argv()")), [])

    def test_context_before_and_after_subcommand_selection(self):
        source = """import click
def report(ctx, param, value):
    print(ctx.invoked_subcommand)
@click.group()
@click.option("--quiet", callback=report)
@click.pass_context
def tool(ctx, quiet):
    print(ctx.invoked_subcommand)
@tool.command()
def show(): pass
tool()
"""
        for row in self.readings(fence(source) + "$ python run.py show", ["6.7", "8.5.1"]):
            call = row["value"]["calls"][0]
            self.assertEqual(call["invoked_subcommand"], "show")
            self.assertIsNone(call["callback_trace"][0]["invoked_subcommand"])

    def test_prompt_replay_preserves_implicit_none(self):
        source = """import click
def report(ctx, param, value):
    print(value)
@click.command()
@click.option("--shade", prompt=True, callback=report, default="")
def tool(shade): print(shade)
tool()
"""
        sample = fence(source) + "I run the program without arguments.\nShade []: blue"
        before, after = self.readings(sample, ["7.1.2", "8.0.0"])
        self.assertEqual(len(before["value"]["calls"][0]["callback_trace"]), 1)
        self.assertEqual(
            [row["value"] for row in after["value"]["calls"][0]["callback_trace"]], ["'blue'", "None"]
        )

    def test_alias_destination_and_constructor_default_are_distinguished(self):
        name = fence('@click.command()\n@click.option("/n","/name")\ndef cli(name): print(name)')
        before, after = self.readings(
            name + "TypeError: cli() got an unexpected keyword argument 'n'", ["6.7", "7.0"]
        )
        self.assertEqual(before["value"], {"name": "name", "matches_callback": True})
        self.assertEqual(after["value"], {"name": "n", "matches_callback": False})
        default = fence(
            '@click.command()\n@click.option("--tags",multiple=True,default=False)\ndef cli(tags): pass'
        )
        traceback = "in get_default\nTypeError: bad default"
        (record,) = self.readings(default + traceback, ["8.0.0"])
        self.assertEqual(record["value"], {"stage": "construction", "exception": "ValueError"})

    def test_missing_subcommands_and_imported_bodies_use_only_the_display(self):
        fragment = """from other import plugin
import click
@click.group()
def tool(): pass
tool.add_command(plugin)
"""
        display = (
            "$ utility\nUsage: utility [OPTIONS] COMMAND [ARGS]...\nCommands:\n  import  Import values."
        )
        sample = fence(fragment) + display
        before, after = self.readings(sample, ["8.1.7", "8.5.1"])
        self.assertEqual(before["value"]["exit_code"], 0)
        self.assertEqual(after["value"]["exit_code"], 2)
        self.assertIn("Import values.", after["value"]["output"])
        self.assertNotIn("other", json.dumps(infer(sample)[0]["spec"]))

    def test_forward_follows_only_declared_siblings(self):
        for item in self.readings(fence(_FORWARD) + "$ top third", ["7.1.2", "8.5.1"]):
            self.assertEqual(
                [entry["command"] for entry in item["value"]["calls"]], ["top", "third", "second", "first"]
            )


if __name__ == "__main__":
    unittest.main()

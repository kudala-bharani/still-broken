"""Grounded Click examples and revalidation in isolated release workers."""

from __future__ import annotations

import copy
import json
import unittest
from unittest.mock import patch

from stillbroken.lab.click_cases import infer, measure, validate
from stillbroken.lab.engine import replay, run
from stillbroken.lab.pins import PINS
from stillbroken.runner._pins import wheel_dir

_FENCE = chr(96) * 3


def fenced(code, syntax="python"):
    return f"{_FENCE}{syntax}\n{code.strip()}\n{_FENCE}\n"


def demo(
    decorator='@click.option("-v", count=True, default=3)', invocation='CliRunner().invoke(cmd, ["-v"])'
):
    return f"""import click
from click.testing import CliRunner

@click.command()
{decorator}
def cmd(**opts):
    print(opts)

{invocation}
"""


class ClickReaderTests(unittest.TestCase):
    def read(self, code, count=1):
        items = infer(code)
        self.assertEqual(len(items), count)
        for item in items:
            self.assertTrue(all(piece in code for piece in item["evidence"]))
            self.assertLessEqual(sum(map(len, item["evidence"])), 1536)
            self.assertTrue(item["limit"])
            self.assertTrue(item["summary"])
            self.assertEqual(item["spec"], json.loads(json.dumps(item["spec"])))
            validate(item["spec"])
        return [item["spec"] for item in items]

    def test_direct_call_and_conversion_preserve_input_types(self):
        specs = self.read(
            fenced("""
import click
click.BOOL(1)
click.BOOL("1")
click.FloatRange(-1, 4, clamp=True).convert("5", None, None)
click.Choice(("red", "blue"), case_sensitive=False)("RED")
"""),
            4,
        )
        self.assertIs(type(specs[0]["value"]), int)
        self.assertIs(type(specs[1]["value"]), str)
        self.assertEqual(specs[2]["action"], "convert")
        self.assertEqual(specs[2]["type"], {"kind": "FloatRange", "min": -1, "max": 4, "clamp": True})
        self.assertEqual(specs[3]["type"]["choices"], ["red", "blue"])
        self.read("click.BOOL(1)\n" * 15)
        self.read("\n".join(f"click.INT({i})" for i in range(20)), 4)

    def test_decorator_order_literal_defaults_shell_and_group(self):
        code = fenced("""
@click.group(context_settings={"help_option_names": ["-h", "--help"]})
@click.option("-v", count=True)
def tool(v):
    pass

@tool.command("run")
@click.option("--pair", type=(str, int), default=("abc", 1))
@click.argument("rest", nargs=-1)
def entry(pair, rest):
    click.echo(repr((pair, rest)))

tool()
""") + fenced('$ python tool.py -vv run --pair "two words" 7 extra', "console")
        (spec,) = self.read(code.replace("\n", "\r\n"))
        self.assertEqual(spec["argv"], ["-vv", "run", "--pair", "two words", "7", "extra"])
        self.assertEqual(spec["invoke"]["prog_name"], "tool.py")
        self.assertEqual(spec["command"]["commands"][0]["name"], "run")
        opts = spec["command"]["commands"][0]["params"]
        self.assertEqual([p["kind"] for p in opts], ["option", "argument"])
        self.assertEqual(opts[0]["attrs"]["default"], {"tuple": ["abc", 1]})

    def test_no_auto_invocation_or_cross_pairing(self):
        source = demo(invocation="cmd()")
        self.read(source, 0)
        self.read(fenced(source) + fenced("$ other --help", "console"), 0)
        self.read(fenced(source) + fenced("$ python example.py --help", "console"))
        self.read(fenced(source) + fenced("$ python example.py --n $(other)", "console"), 0)
        self.read(fenced(source) + fenced("$ python example.py --help | other", "console"), 0)
        self.read(demo(invocation='CliRunner().invoke(wrong, ["-v"])'), 0)
        self.read(demo(invocation="CliRunner().invoke(cmd, argv)"), 0)

    def test_direct_constructors_nested_tests_and_aliases(self):
        code = """
import click as c
from click.testing import CliRunner as Tester
cmd = c.Command("app", params=[c.Option(["--n"], type=int), c.Argument(["item"])])
Tester().invoke(cmd, ["--n", "4", "red"])
"""
        (spec,) = self.read(code)
        self.assertEqual(spec["argv"], ["--n", "4", "red"])
        self.assertEqual(spec["command"]["params"][0]["attrs"], {"type": "int"})
        self.read(code.replace("params=[", "callback=load, params=["), 0)
        nested = """
from click import command, option
from click.testing import CliRunner

def test_case():
    @command()
    @option("--item")
    def do(item):
        print(item)

    runner = CliRunner()
    runner.invoke(do, "--item green")
"""
        (spec,) = self.read(nested)
        self.assertEqual(spec["argv"], ["--item", "green"])

    def test_shell_inline_and_bound_choice(self):
        source = """
import click
COLORS = "Green", "Blue"
@click.command()
@click.option("--color", type=click.Choice(COLORS, case_sensitive=False), prompt=True)
def cli(color):
    print(color)
"""
        tick = chr(96)
        example = fenced(source) + f"I ran {tick}cli --color green{tick}."
        (spec,) = self.read(example)
        self.assertEqual(spec["command"]["params"][0]["attrs"]["type"]["choices"], ["Green", "Blue"])
        self.read(example.replace("COLORS =", "COLORS = ()\nCOLORS ="), 0)
        prompt = fenced(source) + "Without any arguments, I entered 'blue' at the prompt."
        (spec,) = self.read(prompt)
        self.assertEqual(spec["invoke"]["input"], "blue\n")
        self.read(prompt.replace("Without any arguments", "Sometimes"), 0)

    def test_single_flag_needs_both_concrete_member_and_supply_condition(self):
        tick = chr(96)
        shape = f"A single {tick}--skip-*{tick} flag with {tick}is_flag=True, default=True{tick}."
        outcome = " The value stays True when the flag is passed."
        member = f" Here is {tick}--skip-update{tick}."
        self.read(shape + outcome, 0)
        self.read(shape + member, 0)
        (spec,) = self.read(shape + outcome + member)
        self.assertEqual(spec["argv"], ["--skip-update"])

    def test_both_scripts_are_matched_to_their_own_filename(self):
        one = demo('@click.option("--one", flag_value=True)', "cmd()")
        two = demo('@click.option("--one", flag_value=1)', "cmd()")
        code = fenced("# flag.py\n" + one) + fenced("# value.py\n" + two)
        code += fenced("$ ./value.py\n$ ./flag.py", "shell")
        specs = self.read(code, 2)
        by_name = {
            s["invoke"]["prog_name"]: s["command"]["params"][0]["attrs"]["flag_value"] for s in specs
        }
        self.assertIs(by_name["flag.py"], True)
        self.assertIs(type(by_name["value.py"]), int)

    def test_ignore_unknown_types_custom_decorators_and_callbacks(self):
        bad = [
            '@click.option("--n", type=click.Path())',
            '@click.option("--n", type=click.File("w"))',
            '@click.option("--n", type=Unknown())',
            '@click.option("--n", callback=arbitrary)',
            '@click.option("--n", type=lambda x: x)',
            '@click.option("--n", default=read())',
            '@click.option("--n", default=true)',
            '@click.option("--n", cls=Custom)',
            '@click.option("--n", **attrs)',
            "@click.version_option()",
        ]
        for decorator in bad:
            with self.subTest(decorator=decorator):
                self.read(demo(decorator), 0)
        self.read(demo().replace("print(opts)", "change_state(opts)"), 0)
        self.read("click.BOOL(compute())", 0)
        self.read("click.BOOL.convert(1, param, ctx)", 0)
        self.read("click.BOOL(1)\n" + "x" * 32_000, 0)
        self.read("click.FLOAT(" + "(" * 2000 + "1" + ")" * 2000 + ")", 0)

    def test_standalone_runner_observations_require_the_actual_symptom(self):
        self.read("CliRunner(mix_stderr=False)", 0)
        self.read("CliRunner() and result.stderr", 0)
        (item,) = self.read(
            "CliRunner(mix_stderr=False)\nTypeError: got an unexpected keyword argument 'mix_stderr'"
        )
        self.assertEqual(item, {"action": "runner", "runner": {"mix_stderr": False}})
        error = "CliRunner()\nresult.stderr\nValueError: stderr not separately captured"
        (item,) = self.read(error + "\nSuggested fix: use CliRunner(mix_stderr=False)")
        self.assertEqual(item, {"action": "stderr", "runner": {}})

    def test_tampered_schemas_fail_before_import(self):
        (original,) = self.read(demo())
        malformed = [None, {}, [], {"action": "call", "type": "File", "value": 1}]
        for key, value in [
            ("action", "exec"),
            ("argv", ["\x1b[31m"]),
            ("argv", [""] * 25),
            ("invoke", {"input": "\n" * 30}),
            ("invoke", {"complete_var": "PATH"}),
            ("invoke", {"env": {"THE=KEY": "bad"}}),
            ("invoke", {"terminal_width": 10**8}),
            ("runner", {"capture": "fd"}),
        ]:
            malformed.append({**original, key: value})
        for key, value in [
            ("type", "Path"),
            ("type", {"kind": "Choice", "choices": ["ok"], "case_sensitive": 1}),
            ("type", {"kind": "FloatRange", "max": float("inf")}),
            ("default", {"tuple": [{"tuple": [[[]]]}]}),
            ("nargs", True),
            ("prompt", "\x00"),
            ("callback", "anything"),
            ("is_flag", 1),
            ("shell_complete", "anything"),
            ("count", None),
        ]:
            tampered = copy.deepcopy(original)
            tampered["command"]["params"][0]["attrs"][key] = value
            malformed.append(tampered)
        with patch("builtins.__import__", side_effect=AssertionError("Unexpected import")):
            for spec in malformed:
                with self.subTest(spec=spec), self.assertRaises(ValueError):
                    measure(spec)


@unittest.skipUnless(wheel_dir().exists(), "Fetch the pinned wheels to exercise the isolated worker.")
class ClickWheelTests(unittest.TestCase):
    def observe(self, example, versions=("8.1.8", "8.5.1")):
        (proposal,) = infer(example)
        matrix = run("click", proposal["spec"], list(versions))
        self.assertEqual(matrix["observed"], len(versions), [row["error"] for row in matrix["releases"]])
        return [row["result"] for row in matrix["releases"]]

    def test_type_conversions_across_a_release_boundary(self):
        before, after = self.observe("click.BOOL(1)", ("8.2.1", "8.2.2"))
        self.assertEqual(before, {"value": {"type": "bool", "value": "True"}})
        self.assertEqual(after, {"exception": "AttributeError"})

    def test_real_prompt_input_ends_even_when_an_old_prompt_repeats(self):
        sample = demo(
            '@click.option("--name", prompt=True, confirmation_prompt=True, default="example")',
            r'CliRunner().invoke(cmd, input="\n\n", standalone_mode=False)',
        )
        for result in self.observe(sample):
            self.assertEqual(result["value"]["exception"], "Abort")
            self.assertIn("Repeat for confirmation", result["value"]["output"])
        for result in self.observe(sample.replace(r"\n\n", r"cat\ncat")):
            self.assertEqual(result["value"]["calls"][0]["params"], "{'name': 'cat'}")

    def test_static_echo_distinguishes_the_error_stream(self):
        code = demo("", "CliRunner().invoke(cmd, [])").replace(
            "print(opts)", 'click.echo("ok")\n    click.echo("warning", err=True)'
        )
        old, new = self.observe(code)
        self.assertEqual(old["value"]["stdout"], "ok\nwarning\n")
        self.assertIsNone(old["value"]["stderr"])
        self.assertEqual(new["value"]["stdout"], "ok\n")
        self.assertEqual(new["value"]["stderr"], "warning\n")

    def test_env_with_incomplete_groups_and_source(self):
        example = (
            demo(
                '@click.option("--pair", nargs=2, multiple=True)',
                'CliRunner().invoke(cmd, [], auto_envvar_prefix="TEST", env={"TEST_PAIR": "a b c"})',
            )
            .replace("def cmd(**opts):", "@click.pass_context\ndef cmd(ctx, **opts):")
            .replace("print(opts)", 'print(ctx.get_parameter_source("pair"))')
        )
        for result in self.observe(example):
            call = result["value"]["calls"][0]
            self.assertEqual(call["sources"]["pair"], "ENVIRONMENT")
            self.assertEqual(call["params"], "{'pair': (('a', 'b'),)}")

    def test_default_conversion_counter_never_runs_reported_code(self):
        sample = fenced("""
import click

class TestType(click.ParamType):
    def convert(self, value, param, ctx):
        raise AssertionError("This would fail if run")

@click.command()
@click.option("--value", type=TestType(), default="10")
def cli(value):
    pass
""")
        self.assertEqual(infer(sample), [])
        report = "Type conversion runs twice on default values.\n" + sample
        (proposal,) = infer(report)
        self.assertNotIn("TestType", json.dumps(proposal["spec"]))
        for result in self.observe(report):
            self.assertEqual(result["value"], {"exit_code": 0, "conversions": 1, "input_types": ["str"]})

    def test_mutable_defaults_are_compared_without_executing_mutations(self):
        code = """
import click
from click.testing import CliRunner
@click.command()
@click.option("--items", type=click.UNPROCESSED, default=[])
def cmd(items):
    items.append("untrusted")
runner = CliRunner()
runner.invoke(cmd, [])
"""
        text = "Shared default list\n" + fenced(code)
        self.assertEqual(infer(text), [])
        report = "Shared default list\n" + fenced(code + "runner.invoke(cmd, [])")
        (sample,) = infer(report)
        self.assertNotIn("untrusted", json.dumps(sample["spec"]))
        for result in self.observe(report):
            self.assertIs(result["value"]["same_list"], True)

    @unittest.skipUnless(
        all((wheel_dir() / PINS["click"][v]["filename"]).is_file() for v in ("7.1.2", "8.0.1", "8.0.2")),
        "Fetch historical wheels for cross-process sentinel and default checks.",
    )
    def test_old_release_boundaries_and_stable_receipts(self):
        versions = ["7.1.2", "8.0.1", "8.0.2"]
        option = '@click.option("--tag", multiple=True, is_flag=False, flag_value="default")'
        code = demo(option, 'CliRunner().invoke(cmd, ["--tag", "--tag", "blue"])')
        (proposal,) = infer(code)
        result = run("click", proposal["spec"], versions)
        self.assertEqual(result["observed"], 3)
        call = result["releases"][1]["result"]["value"]["calls"][0]
        self.assertTrue(call["object_addresses_removed"])
        self.assertNotIn("0x", call["params"])
        self.assertTrue(replay(result["receipt"])["comparison"]["matches"])
        literal = "<object object at 0x12345678>"
        for observed in self.observe(demo(option, f'CliRunner().invoke(cmd, ["--tag", "{literal}"])')):
            self.assertIn(literal, observed["value"]["calls"][0]["params"])
        count = fenced("""
import click
class Scalar(click.ParamType):
    def convert(self, value, param, ctx):
        raise RuntimeError

@click.command()
@click.option("--level", type=Scalar(), default="10")
def cli(level):
    pass
""")
        counts = self.observe("Converts the default twice.\n" + count, versions)
        self.assertEqual([v["value"]["conversions"] for v in counts], [1, 2, 1])


if __name__ == "__main__":
    unittest.main()

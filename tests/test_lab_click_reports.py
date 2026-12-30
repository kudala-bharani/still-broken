"""Regression examples for discarded controls, prompts, and partial Click reports."""

from __future__ import annotations

import copy
import json
import unittest

from stillbroken.lab.click_cases import infer, validate
from stillbroken.lab.engine import run
from stillbroken.runner._pins import wheel_dir

_TICK = chr(96)


def fence(source):
    marker = _TICK * 3
    return f"{marker}\n{source.strip()}\n{marker}\n"


_MISC = """@click.command()
@click.option("--tone", type=click.Choice(("red", "blue")))
def demo(tone):
    print(tone)
demo()
"""

_GROUP = """@click.group()
def root(): pass

@root.command()
@click.pass_context
def without(ctx):
    ctx.invoke(target)

@click.command()
@click.argument("item", required=False)
def target(item):
    print(item)

root.add_command(target, "with")
root()
"""

_PROMPT = """@click.command()
@click.option("--names", prompt="Names", multiple=True)
def demo(names): pass
demo()
"""

_ENUM = """from enum import StrEnum, auto
class Tone(StrEnum):
    LIGHT = auto()
    DARK = "dark"
@click.option("--tone", type=click.Choice(list(Tone)))
"""

_DIAGNOSTIC = "Error: Invalid value for '--tone': 'unknown' is not a valid choice."


class ReportTests(unittest.TestCase):
    def read(self, report, count=1):
        candidates = infer(report)
        self.assertEqual(len(candidates), count, candidates)
        for item in candidates:
            self.assertTrue(all(excerpt in report for excerpt in item["evidence"]))
            self.assertLessEqual(sum(map(len, item["evidence"])), 1536)
            validate(json.loads(json.dumps(item["spec"])))
        return [item["spec"] for item in candidates]

    def test_group_placeholder_has_a_declared_setting_and_usage_discrepancy(self):
        report = "click.Group(invoke_without_command=True) shows required COMMAND in usage"
        (spec,) = self.read(report)
        self.assertEqual(spec["action"], "help")
        self.assertTrue(spec["command"]["attrs"]["invoke_without_command"])
        for other in (
            report.partition(" shows")[0],
            report.replace("invoke_without_command=True", "chain=True"),
            report + " chain=True",
            report.replace("COMMAND", "ARG"),
        ):
            self.read(other, 0)

    def test_same_destination_witness_must_identify_the_actual_parameter(self):
        pair = """@click.option("--settings", "mode", type=str, default="auto", ...)
@click.option("--quiet", "mode", flag_value="off", is_flag=True, ...)"""
        report = fence(pair) + "\n(no flags) -> mode='False'"
        (spec,) = self.read(report)
        self.assertEqual(spec["argv"], [])
        self.assertEqual([p["decls"][0] for p in spec["command"]["params"]], ["--settings", "--quiet"])
        self.assertIn("ellipses", infer(report)[0]["limit"])
        for other in (
            fence(pair),
            report.replace("mode=", "other="),
            report.replace('"mode"', '"state"', 1),
            report.replace("...", "callback=my_function"),
            report + "\ndefault_map = custom",
        ):
            self.read(other, 0)
        out = run("click", spec, ["8.1.8", "8.5.1"])
        self.assertEqual(out["distinct"], 2)
        self.assertIn("'False'", out["releases"][0]["result"]["value"]["calls"][0]["params"])
        self.assertIn("'auto'", out["releases"][1]["result"]["value"]["calls"][0]["params"])

    def test_count_and_shared_destination_failures_outrank_their_controls(self):
        report = "Count combines repeats with the default\n" + fence("""
@click.command()
@click.option("-v", count=True, default=4)
def cli(v): pass
cli([])
cli(["-vv"])
""")
        self.assertEqual(self.read(report, 2)[0]["argv"], ["-vv"])
        pair = "Conflicting flags used together\n" + fence("""
@click.command()
@click.option("--green", "tone", flag_value="green")
@click.option("--red", "tone", flag_value="red")
def cli(tone): pass
cli(["--green"])
cli(["--red"])
cli(["--green", "--red"])
""")
        self.assertEqual(self.read(pair, 3)[0]["argv"], ["--green", "--red"])

    def test_sibling_invocation_is_local_bounded_and_preserves_the_alias(self):
        (spec,) = self.read(_GROUP + "$ python3 /tmp/show.py without")
        source, target = spec["command"]["commands"]
        self.assertEqual(target["name"], "target")
        self.assertEqual(target["registered_as"], "with")
        self.assertEqual(source["dispatch"], {"target": "with", "kwargs": {}})
        for target_name in ("unregistered", "without"):
            changed = copy.deepcopy(spec)
            changed["command"]["commands"][0]["dispatch"]["target"] = target_name
            with self.assertRaises(ValueError):
                validate(changed)
        self.read(_GROUP.replace("ctx.invoke(target)", "ctx.invoke(other)") + "$ root without", 0)

    def test_displayed_help_requires_a_matching_option_or_usage(self):
        page = "Usage: tool.py [OPTIONS]\nOptions:\n  --tone [red|blue]\n  --help  Info"
        (spec,) = self.read(fence(_MISC) + page)
        self.assertEqual((spec["action"], spec["prog_name"]), ("help", "tool.py"))
        self.read(fence(_MISC) + page.replace("--tone", "--unknown"), 0)
        self.read(fence(_MISC) + "Options:\n  --tone [red|blue]", 0)
        self.read(fence(_MISC) + f"Open {_TICK}tool.py{_TICK}.", 0)

    def test_script_labels_are_lexical_and_guarded(self):
        label = f"See {_TICK}types.py{_TICK}.\n"
        line = "$ poetry run python package/__init__.py --tone blue"
        (spec,) = self.read(label + fence(_MISC) + line)
        self.assertEqual(spec["invoke"]["prog_name"], "__init__.py")
        self.assertEqual(spec["argv"], ["--tone", "blue"])
        source = _MISC.replace("demo()\n", 'if __name__ != "__main__": demo()\n')
        self.read(fence(source) + line, 0)
        self.read("Shell completion broken\n" + fence(_MISC) + line, 0)
        self.read(fence(_MISC) + line + "| head", 0)
        self.read(fence(_MISC) + line + " " * 24 + "prompt", 0)

    def test_separate_test_block_does_not_rebind_another_command(self):
        test = """from click.testing import CliRunner
def test_tone():
    args = ["--tone", "blue"]
    result = CliRunner().invoke(demo, args)
"""
        (spec,) = self.read(fence(_MISC) + fence(test))
        self.assertEqual(spec["argv"], ["--tone", "blue"])
        self.read(fence(_MISC) + fence("from other import demo\n" + test), 0)
        self.read(
            fence(_MISC) + fence(_MISC.replace("click.Choice", "app.Choice")) + "$ demo --tone red", 0
        )

    def test_option_prompt_can_be_isolated_without_inventing_argv(self):
        text = "Names: abc\nError: Value must be an iterable."
        (spec,) = self.read(fence(_PROMPT) + text)
        self.assertEqual(spec["action"], "prompt")
        self.assertEqual(spec["input"], "abc\n")
        self.assertNotIn("argv", spec)
        self.read(fence(_PROMPT) + text.replace("Names:", "Values:"), 0)
        self.read(fence(_PROMPT) + "Names: abc", 0)
        group = _GROUP.replace(
            '@click.argument("item", required=False)', '@click.option("--item", prompt=True)'
        )
        self.read(fence(group) + "$ root with", 0)
        (shown,) = self.read(fence(group) + "$ root with\nItem: hello")
        self.assertEqual(shown["invoke"]["input"], "hello\n")

    def test_partial_group_only_reaches_the_parser(self):
        code = """@click.group()
@click.option("-p", "--profile")
def tool(...): ...
@tool.command()
..."""
        (spec,) = self.read(fence(code) + "$ tool -p name")
        self.assertEqual(spec["action"], "parse")
        self.assertEqual(spec["argv"], ["-p", "name"])
        self.read(fence(code) + "$ tool --help", 0)
        self.read(fence(code) + "$ tool -p ...", 0)
        self.read(
            fence(code.replace('"--profile")', '"--profile", prompt=True)')) + "$ tool -p name",
            0,
        )

    def test_enum_diagnostics_accept_only_literal_members(self):
        (spec,) = self.read(fence(_ENUM) + _DIAGNOSTIC)
        self.assertEqual(spec["argv"], ["--tone", "unknown"])
        kind = spec["command"]["params"][0]["attrs"]["type"]
        self.assertEqual(kind["members"], [["LIGHT", "light"], ["DARK", "dark"]])
        for forbidden in ("LIGHT = lookup()", "def custom(self): pass", '_PRIVATE = "x"'):
            self.read(fence(_ENUM.replace("LIGHT = auto()", forbidden)) + _DIAGNOSTIC, 0)
        self.read(fence(_ENUM) + _DIAGNOSTIC.replace("--tone", "--other"), 0)
        expected = fence(_ENUM) + "Expected output:\n" + fence(_DIAGNOSTIC)
        self.read(expected, 0)
        actual = _DIAGNOSTIC.replace("a valid choice", "one of the above")
        (case,) = infer(expected + "Actual output:\n" + fence(actual))
        self.assertIn(actual, case["evidence"])
        kind["members"][0][0] = "__class__"
        with self.assertRaises(ValueError):
            validate(spec)

    def test_reported_short_option_and_concrete_failure_needed(self):
        key = _TICK
        report = f"My short option {key}-abc{key}. Wrong option {key}-abcd{key}\nError: No such option: -a"
        (spec,) = self.read(report)
        self.assertEqual(spec["argv"], ["-abcd"])
        self.read(report.replace("option: -a", "option: -b"), 0)
        self.read(report.replace("Wrong option", "Example option"), 0)

    def test_feature_only_examples_and_unrelated_return_values_are_omitted(self):
        sample = fence(_MISC) + "$ demo --tone red"
        wish = "Feature request\nI would like another default.\n"
        self.read(wish + sample, 0)
        self.read(wish + "It currently crashes.\n" + sample)
        self.read("Missing return_value\n" + sample, 0)
        self.read("Missing return_value\n" + sample.replace("print(tone)", "return tone"))
        source = _MISC.replace("def demo(tone):", "@click.pass_context\ndef demo(ctx, tone):")
        self.read(
            "Missing return_value\n"
            + fence(source.replace("print(tone)", "return ctx"))
            + "$ demo --tone red",
            0,
        )

    def test_detached_help_resolves_only_explicit_map_data(self):
        code = fence('@click.option("--yes/--no", show_default=True)')
        phrase = "The default_map is " + _TICK + '{"yes": False}' + _TICK
        report = code + phrase + ". I asked for --help."
        (spec,) = self.read(report)
        self.assertEqual(spec["command"]["attrs"]["context_settings"]["default_map"], {"yes": False})
        self.read(report.replace("False", "get()"), 0)
        self.read(report.replace('"yes"', '"other"'), 0)
        self.read(report + phrase, 0)

    def test_malformed_range_is_disclosed(self):
        report = "Incorrect --help display\n" + fence(
            '@click.option("--speed", type=click.IntRange(0, 3 clamp=True))'
        )
        (spec,) = self.read(report)
        self.assertEqual(spec["action"], "help")
        self.assertIn("comma", infer(report)[0]["limit"])
        self.read(report.replace("3 clamp", "f() clamp"), 0)


@unittest.skipUnless(wheel_dir().exists(), "Fetch pinned wheels to exercise isolated measurements.")
class TranscriptWheelTests(unittest.TestCase):
    def observe(self, example):
        (proposal,) = infer(example)
        matrix = run("click", proposal["spec"], ["8.1.8", "8.5.1"])
        self.assertEqual(matrix["observed"], 2, matrix["releases"])
        return [r["result"]["value"] for r in matrix["releases"]]

    def test_dispatch_calls_registered_target_with_omitted_argument(self):
        for result in self.observe(fence(_GROUP) + "$ root without"):
            self.assertEqual(len(result["calls"]), 3)
            self.assertIn("'item':", result["calls"][-1]["params"])

    def test_replay_records_prompt_error_and_stops_at_eof(self):
        results = self.observe(fence(_PROMPT) + "Names: x\nError: Value must be an iterable.")
        self.assertTrue(any("Error:" in r["output"] and r["exception"] == "Abort" for r in results))

    def test_enum_diagnostic_changes_across_wheels(self):
        older, newer = self.observe(fence(_ENUM) + _DIAGNOSTIC)
        self.assertEqual(older["exit_code"], 2)
        self.assertEqual(newer["exit_code"], 2)
        self.assertIn("unknown", newer["output"])
        self.assertNotEqual(older["output"], newer["output"])

    def test_runner_return_value_and_context_color_are_observed(self):
        sample = _MISC.replace("print(tone)", "return tone").removesuffix("demo()\n")
        sample += 'result = CliRunner().invoke(demo, ["--tone", "red"], standalone_mode=False)\nprint(result.return_value)'
        for result in self.observe(sample):
            self.assertEqual(result["return_value"], "'red'")
        color = sample.replace("return tone", "print(ctx.color)").replace(
            "def demo(tone):", "@click.pass_context\ndef demo(ctx, tone):"
        )
        color = color.partition("print(result")[0].replace("standalone_mode=False", "color=True")
        for result in self.observe(color):
            self.assertIn("context_color", result["calls"][0])


if __name__ == "__main__":
    unittest.main()

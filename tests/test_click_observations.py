"""End-to-end checks for the literal Click workflow reader and its closed schema."""

from __future__ import annotations

import json
import unittest

from stillbroken.lab import click_cases, click_observations as observations, service
from stillbroken.lab.engine import inspect_receipt, run


class ObservationTests(unittest.TestCase):
    def plan(self, text):
        proposals = observations.infer(text)
        self.assertTrue(proposals, text)
        case = service._candidate("click", text, proposals[0])
        spec = case["spec"]
        self.assertRegex(spec["function"], "^[a-z_]+$")
        self.assertTrue(all(piece in text for piece in case["evidence"]))
        click_cases.validate(json.loads(json.dumps(spec)))
        return spec

    def rows(self, text, versions=("7.0", "8.5.1")):
        spec = self.plan(text)
        response = run("click", spec, list(versions))
        self.assertEqual(response["observed"], len(versions), [r["error"] for r in response["releases"]])
        self.assertEqual(inspect_receipt(response["receipt"])["spec"], spec)
        return [row["result"] for row in response["releases"]]

    def test_prompt_protocol_tracks_next_instead_of_iterator_loop(self):
        text = """Manual iteration fails
``` pycon
In [21]: import click as tools
In [22]: with tools.progressbar(range(2, 10, 2)) as track:
    ...:     next(track)
    ...:     next(track)
TypeError: object is not an iterator
```"""
        spec = self.plan(text)
        self.assertEqual(click_cases.infer(text)[0]["spec"], spec)
        self.assertEqual(spec["items"], 4)
        self.assertEqual(spec["steps"], ["next", "next"])
        old, changed, now = self.rows(text, ("3.3", "7.0", "8.5.1"))
        self.assertEqual(old["value"]["paced"]["positions"], [1, 2])
        self.assertEqual(changed["value"]["paced"]["exception"], "TypeError")
        self.assertEqual(changed["value"]["paced"]["phase"], "next")
        self.assertEqual(now["value"]["paced"]["positions"], [0, 0])

    def test_counter_and_clock_are_distinct_alternatives(self):
        text = "with click.progressbar(length=4) as bar:\n    bar.update(0)"
        self.assertEqual(
            [candidate["spec"]["function"] for candidate in click_cases.infer(text)],
            ["progress", "progress_trace"],
        )

    def test_redirected_output_and_loop_positions(self):
        text = """from click import progressbar as progress
from time import sleep as simulate
labels = ["first","second","third"]
with progress(labels, label="Indexing") as task:
    for entry in task:
        simulate(45)
"""
        old, middle, current = self.rows(text, ("5.1", "7.0", "8.1.8"))
        self.assertEqual(old["value"]["immediate"]["positions"], [1, 2, 3])
        self.assertEqual(middle["value"]["immediate"]["positions"], [0, 1, 2])
        self.assertEqual(middle["value"]["redirected"]["output"], "")
        self.assertEqual(current["value"]["redirected"]["output"], "Indexing\n")
        self.assertEqual(current["value"]["paced"]["on_exit_position"], 3)

    def test_updates_use_bounded_bindings_not_elapsed_wall_time(self):
        text = """weights = [4, 1, 2]
with click.progressbar(length=7, label="Index") as tracker:
    for amount in weights:
        time.sleep(amount)
        tracker.update(amount)
"""
        older, modern = self.rows(text)
        self.assertEqual(older["value"]["paced"]["on_entry"], "")
        self.assertIn("Index", older["value"]["paced"]["after_first_step"])
        self.assertIn("0%", modern["value"]["paced"]["on_entry"])
        self.assertEqual(modern["value"]["paced"]["positions"], [4, 5, 7])
        self.assertFalse(observations.infer(text.replace("time.sleep", "pause")))

    def test_progress_bindings_keyword_steps_and_shadowing(self):
        text = """Label missing if isatty is false
import click.termui as ui
n = 5
meter = ui.progressbar(length=n)
with meter:
    meter.update(n_steps=2)
    meter.update(n_steps=3)"""
        spec = self.plan(text)
        self.assertEqual(spec["steps"], [2, 3])
        self.assertEqual(spec["length"], 5)
        self.assertFalse(observations.infer(text.replace("with meter:", "with other:")))
        self.assertFalse(observations.infer(text.replace("n_steps=", "count=")))
        self.assertFalse(observations.infer(text.replace("with meter:", "meter = get()\nwith meter:")))
        self.assertFalse(observations.infer(text.replace("n = 5", "ui = dummy()")))

    def test_zero_length_is_not_a_default_or_a_terminal_width(self):
        text = "with click.progressbar(length=0) as bar:\n    pass"
        self.assertEqual(self.plan(text)["length"], 0)
        self.assertFalse(observations.infer(text.replace("length=0", "length=False")))
        self.assertFalse(observations.infer(text.replace("length=0", "length=0, width=0")))
        self.assertFalse(observations.infer(text.replace("length=0", "length=-1")))

    def test_zero_step_has_a_separate_timing_control(self):
        text = """Progress fails
``` python
with click.progressbar(length=9) as counter:
    counter.update(0)
```"""
        old, fixed = self.rows(text, ("6.7", "7.0"))
        self.assertEqual(old["value"]["immediate"]["positions"], [0])
        self.assertEqual(old["value"]["paced"]["exception"], "ZeroDivisionError")
        self.assertEqual(fixed["value"]["paced"]["positions"], [0])
        unavailable = run("click", self.plan(text), ["3.3"])["releases"][0]
        self.assertIn("lacks an API", unavailable["error"])

    def test_unknown_iterable_is_only_for_explicit_loop_phase_claims(self):
        block = "with click.progressbar(records) as p:\n    for record in p:\n        record.cost"
        text = "Advances before loop body\n" + block
        self.assertEqual(self.plan(text)["items"], 2)
        self.assertIn("neutral", observations.infer(text)[0]["limit"])
        self.assertFalse(observations.infer(block))
        self.assertFalse(observations.infer(text + "()"))
        self.assertFalse(observations.infer(text.replace("records", "load()")))

    def test_formatter_preserves_width_and_definition_tuple_shape(self):
        text = """from click.formatting import HelpFormatter as Layout
f = Layout(width=45, indent_increment=3)
f.write_usage("app", "--detail")
with f.section("Output"):
    f.write_dl([("-x","verbose")], col_max=20)
print(f.getvalue())"""
        for row in self.rows(text):
            self.assertIn("Output:\n   -x  verbose", row["value"]["text"])
        self.assertFalse(observations.infer(text.replace("width=45, ", "")))
        self.assertFalse(observations.infer(text.replace("width=45", "width=0")))
        self.assertFalse(observations.infer(text.replace("f.section", "f.custom")))

    def test_str_explicit_omission_and_multiple_renderings(self):
        text = """MissingParameter is unprintable
There is no message passed and message defaults to None. str(exc) raises TypeError."""
        prior, later = self.rows(text)
        self.assertEqual(prior, {"exception": "TypeError"})
        self.assertIn("Missing parameter", later["value"]["text"])
        self.assertFalse(observations.infer(text.splitlines()[0]))
        reads = """from click.exceptions import UsageError as E
issue = E("missing item")
print(str(issue))
print(repr(issue))
issue.show()"""
        self.assertEqual([c["spec"]["display"] for c in observations.infer(reads)], ["str", "repr", "show"])
        self.assertFalse(observations.infer(reads + "\nissue.show(file=custom)"))
        self.assertFalse(observations.infer(reads.replace('E("missing item")', "E(make_text())")))

    def test_raised_error_with_literal_note_and_context_assignment(self):
        text = """@click.command()
def do():
    problem = click.ClickException("oops")
    problem.add_note("one")
    raise problem"""
        row = self.rows(text, ("8.1.8",))[0]
        self.assertEqual(row["value"]["output"], "Error: oops\n")
        self.assertEqual(row["value"]["exit_code"], 1)
        self.assertFalse(observations.infer(text.replace('"one"', "read_note()")))
        source = """@click.group()
@click.pass_context
def root(context):
    context.command_path = 'tool name'"""
        self.assertEqual(self.rows(source, ("8.1.8",))[0], {"exception": "AttributeError"})
        self.assertFalse(observations.infer(source.replace("@click.pass_context\n", "")))
        self.assertFalse(observations.infer(source.replace("command_path", "other")))

    def test_diagnostic_preserves_spaces_without_running_a_shell(self):
        text = "Boolean rejects trailing blanks\nError: Invalid value for '--force': yes  is not a valid boolean"
        self.assertEqual(self.plan(text)["arguments"], ["yes ", None, None])
        old, new = self.rows(text)
        self.assertEqual(old, {"exception": "BadParameter"})
        self.assertEqual(new["value"], {"type": "bool", "value": "True"})
        self.assertEqual(self.plan(text.replace("yes  is", "'yes ' is")), self.plan(text))
        self.assertFalse(observations.infer(text.replace("yes ", "get_value()")))
        self.assertFalse(observations.infer(text.splitlines()[1]))

    def test_stream_binding_precedes_capture(self):
        text = """CliRunner doesn't capture logging on stdout
```py
logger.addHandler(logging.StreamHandler(sys.stdout))
```
```py
logger.warning('example')
```
```py
def test_report(runner):
    runner.invoke(app, [])
```"""
        result = self.rows(text, ("8.5.1",))[0]["value"]
        self.assertEqual(result["bound_before_invoke"]["outer_stdout"], "probe\n")
        self.assertEqual(result["bound_during_invoke"]["captured_output"], "probe\n")
        self.assertFalse(observations.infer(text.replace("logger.warning", "other.warning")))
        self.assertFalse(observations.infer(text.replace("runner.invoke", "other.invoke")))
        for bad in ("my_output", "sys.stdio", "open('data')"):
            self.assertFalse(observations.infer(text.replace("sys.stdout", bad)))

    def test_csv_writer_preserves_delimiter_inside_runner(self):
        text = """CliRunner misses stdout
import csv
from sys import stdout as stream
from click.testing import CliRunner
@click.command()
def report():
    out = csv.writer(stream, delimiter=";")
    out.writerow(["west", 42])
CliRunner().invoke(report)"""
        for result in self.rows(text):
            self.assertEqual(result["value"]["bound_before_invoke"]["outer_stdout"], "west;42\r\n")
            self.assertEqual(result["value"]["bound_during_invoke"]["captured_output"], "west;42\n")
        self.assertFalse(observations.infer(text.replace("42", "lookup()")))
        self.assertFalse(observations.infer(text.replace("invoke(report)", "invoke(other)")))

    def test_dispatch_compares_call_entrypoint_without_running_classes(self):
        source = """from click.testing import CliRunner
class App(click.Command):
    def __call__(self,*args,**kwargs):
        try:
            return self.main(*args, **kwargs)
        except Issue:
            pass
@click.command(cls=App)
def execute():
    raise Issue()
runner = CliRunner()
runner.invoke(execute)"""
        actual = self.rows(source, ("7.0",))[0]["value"]
        self.assertEqual(actual["direct"], ["call", "main", "caught"])
        self.assertEqual(actual["runner"], ["main", "captured_by_runner"])
        self.assertFalse(observations.infer(source.replace("raise Issue", "raise Other")))
        self.assertFalse(observations.infer(source.replace("click.Command", "other.Command")))

    def test_schemas_reject_additional_instructions_and_unbounded_values(self):
        progress = self.plan("with click.progressbar(range(8)) as bar:\n    next(bar)")
        for diff in (
            {"items": 129},
            {"length": False},
            {"options": {"file": "x"}},
            {"options": {"width": 0}},
            {"options": {"item_show_func": "name"}},
            {"steps": [True]},
            {"steps": [-1]},
            {"steps": ["iterate", "next"]},
            {"steps": ["next"] * 33},
            {"steps": ["custom"]},
            {"function": "arbitrary"},
            {"callback": None},
        ):
            with self.subTest(diff=diff), self.assertRaises(ValueError):
                observations.validate({**progress, **diff})
        for expr in ("range(10000000)", "range(2**31)", "iter([])", "range(True)", "open('x')", "rows()"):
            self.assertFalse(observations.infer(f"with click.progressbar({expr}) as p:\n    next(p)"))
        for expr in ("bar.step(2)", "bar.update(lookup())", "bar.update(*data)", "next(other)"):
            self.assertFalse(observations.infer("with click.progressbar(range(2)) as bar:\n    " + expr))

    def test_nested_schemas_are_explicit(self):
        prefix = {"action": "observation"}
        for invalid in (
            {"function": "runner_dispatch", "base": "Custom"},
            {"function": "runner_stream", "channel": "log", "writer": {"kind": "stream"}, "invoke": {}},
            {
                "function": "runner_stream",
                "channel": "stdout",
                "writer": {"kind": "stream"},
                "invoke": {"env": {}},
            },
            {"function": "help_format", "width": 80, "indent": 2, "writes": [["section", "x"]]},
            {"function": "help_format", "width": 80, "indent": 2, "writes": [["__getattribute__", "x"]]},
            {"function": "raise_error", "error": {"symbol": "Path", "args": [], "kwargs": {}}, "notes": []},
            {"function": "set_command_path", "value": "ok", "attribute": "arbitrary"},
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                observations.validate({**prefix, **invalid})

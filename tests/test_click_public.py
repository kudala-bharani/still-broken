"""Portable Click API examples and negative cases for the bounded input schema."""

from __future__ import annotations

import json
import unittest

from stillbroken.lab import click_cases, click_public as public, service
from stillbroken.lab.engine import inspect_receipt, run


class PublicAPITests(unittest.TestCase):
    def plan(self, text):
        cases = public.infer(text)
        self.assertTrue(cases, text)
        case = cases[0]
        self.assertTrue(all(e and e in text for e in case["evidence"]))
        self.assertLessEqual(sum(map(len, case["evidence"])), 1536)
        spec = case["spec"]
        self.assertEqual(spec["action"], "public_api")
        self.assertRegex(spec["function"], r"^[a-z_]+$")
        public.validate(spec)
        click_cases.validate(json.loads(json.dumps(spec)))
        return spec

    def rows(self, text, versions=("7.1.2", "8.1.8")):
        spec = self.plan(text)
        results = run("click", spec, list(versions))
        self.assertEqual(results["observed"], len(versions), [row["error"] for row in results["releases"]])
        self.assertEqual(inspect_receipt(results["receipt"])["spec"], spec)
        return [row["result"] for row in results["releases"]]

    def test_constructor_signature_can_disappear_and_return(self):
        text = "BadOptionUsage exception no longer accepts the option_name parameter"
        spec = self.plan(text)
        self.assertEqual(click_cases.infer(text)[0]["spec"], spec)
        self.assertEqual(spec["symbol"], "exceptions.BadOptionUsage")
        before, changed, after = self.rows(text, ("5.1", "6.2", "7.0"))
        self.assertEqual(before["value"]["required"], ["option_name", "message"])
        self.assertNotIn("option_name", changed["value"]["parameters"])
        self.assertEqual(after, before)
        self.assertIn("lacks an API", run("click", spec, ["3.3"])["releases"][0]["error"])

    def test_signatures_from_inspection_or_tracebacks(self):
        text = "import inspect\nimport click as c\ninspect.signature(c.Choice.get_metavar)"
        first, second = self.rows(text, ("8.1.8", "8.2.0"))
        self.assertEqual(first["value"]["required"], ["param"])
        self.assertEqual(second["value"]["required"], ["param", "ctx"])
        cause = "TypeError: click.Choice.__init__() got an unexpected keyword argument 'case_sensitive'"
        self.assertEqual(self.plan(cause), self.plan("inspect.signature(click.Choice)"))
        self.assertFalse(public.infer(cause.replace("click.Choice", "other.Choice")))

    def test_member_presence_is_distinct_from_a_missing_operation(self):
        text = """Public metadata changed on click.Path()
Accessing the click.Path.path_type member fails."""
        self.assertEqual(self.plan(text), self.plan("click.Path().path_type"))
        first, later = self.rows(text, ("7.1.2", "8.0.0"))
        self.assertEqual(first, {"value": {"present": True, "value": "Path"}})
        self.assertEqual(later, {"value": {"present": False}})
        self.assertFalse(public.infer(text.replace("click.Path()", "the complete type")))
        self.assertFalse(public.infer(text.replace("path_type", "arbitrary")))

    def test_context_member_does_not_imply_argument_parsing(self):
        text = """Where did Context arguments go?
> args = None
Is this member gone?"""
        self.assertEqual(self.plan(text)["args"], [None])
        self.assertIn("No arguments are parsed", public.infer(text)[0]["limit"])
        self.assertFalse(public.infer(text.partition("Is this")[0]))
        self.assertFalse(public.infer(text.replace("args", "cli_args")))
        row = self.rows("click.Context(click.Command('tool')).args", ("6.2",))[0]
        self.assertEqual(row["value"], {"present": True, "value": []})

    def test_error_print_when_only_submodule_is_imported(self):
        text = """Error rendering the exception
```py
from click.exceptions import UsageError as Problem
saved = Problem("wrong input")
print(saved)
```"""
        for row in self.rows(text, ("3.3", "6.6", "8.5.1")):
            self.assertEqual(row["value"], {"stdout": "wrong input\n", "stderr": ""})
        self.assertEqual(self.plan(text)["display"], "print")
        self.assertEqual(self.plan(text)["symbol"], "exceptions.UsageError")
        for changed in (
            text.replace("print(saved)", "print(other)"),
            text.replace("click.exceptions", "other.exceptions"),
            text.replace("print(saved)", 'saved = Problem("later")\nprint(saved)'),
        ):
            self.assertFalse(public.infer(changed))

    def test_string_representation_and_show_are_different(self):
        base = "from click import exceptions as err\nproblem = err.UsageError('wrong')\n"
        samples = {
            "str(problem)": {"text": "wrong"},
            "repr(problem)": {"text": "UsageError('wrong')"},
            "problem.format_message()": {"text": "wrong"},
            "problem.show()": {"stdout": "", "stderr": "Error: wrong\n"},
            "problem.message": {"present": True, "value": "wrong"},
        }
        for statement, expected in samples.items():
            with self.subTest(statement):
                self.assertEqual(self.rows(base + statement, ("8.1.8",))[0]["value"], expected)
        self.assertFalse(public.infer(base + "problem.show(file=stream)"))

    def test_error_formatter_and_option_name(self):
        text = "print(click.BadParameter('wrong', param_hint='--size').format_message())"
        for row in self.rows(text):
            self.assertEqual(row["value"], {"text": "Invalid value for --size: wrong"})
        row = self.rows("click.NoSuchOption('--missing').option_name", ("8.1.8",))[0]
        self.assertEqual(row["value"]["value"], "--missing")

    def test_literal_construction_does_not_invent_a_comparison_input(self):
        text = "click.Choice([6, 7, 8]) is not allowed"
        spec = self.plan(text)
        self.assertEqual(spec["function"], "constructor")
        self.assertEqual(spec["args"], [[6, 7, 8]])
        self.assertEqual(self.plan(text), self.plan("click.Choice([6, 7, 8])"))
        for row in self.rows(text, ("3.3", "8.5.1")):
            self.assertEqual(row["value"], {"constructed": True, "type": "Choice", "choices": [6, 7, 8]})

    def test_bound_choice_conversion_and_metadata(self):
        code = """from click.types import Choice as C
options = ['A','B']
letter = C(options,case_sensitive=False)
"""
        for row in self.rows(code + "letter.convert('a',None,None)"):
            self.assertEqual(row["value"], {"type": "str", "value": "'A'"})
        info = self.plan(code + "letter.to_info_dict()")
        earlier, later = run("click", info, ["7.1.2", "8.1.8"])["releases"]
        self.assertIn("lacks an API", earlier["error"])
        self.assertEqual(later["result"]["value"]["choices"], ["A", "B"])
        self.assertFalse(public.infer(code + "options.append('C')\nletter.convert('a',None,None)"))

    def test_scalar_range_and_iso_datetime_conversions(self):
        samples = {
            "enabled=click.BOOL\nenabled.convert('yes',None,None)": ("bool", "True"),
            "n=click.IntRange(1,6,clamp=True)\nn('12')": ("int", "6"),
            "from click.types import DateTime\nwhen=DateTime(['%Y-%m-%d'])\nwhen('2023-05-07')": (
                "datetime",
                "datetime.datetime(2023, 5, 7, 0, 0)",
            ),
        }
        for text, (kind, value) in samples.items():
            with self.subTest(text):
                self.assertEqual(self.rows(text, ("8.1.8",))[0]["value"], {"type": kind, "value": value})

    def test_capture_actual_ansi_sequences_and_destinations(self):
        text = """import click as cli
cli.echo(cli.style('go', fg='green'), color=True)
cli.secho('stay', bold=True, color=False, err=True)"""
        for row in self.rows(text):
            self.assertEqual(row["value"], {"stdout": "\x1b[32mgo\x1b[0m\n", "stderr": "stay\n"})

    def test_only_literal_helper_output_becomes_context_measurement(self):
        text = """from click import command,pass_context,style,echo,secho
def render():
    echo(style('forced', fg='red'),color=True)
    secho('ambient',fg='blue')
    secho('never',fg='blue',color=False)
@command()
@pass_context
def cli(ctx):
    ctx.color = False
    render()
    ctx.color = True
    render()"""
        spec = self.plan(text)
        self.assertEqual(spec["contexts"], [False, True])
        self.assertEqual(len(spec["calls"]), 3)
        self.assertNotIn("render", json.dumps(spec))
        self.assertIn("lacks an API", run("click", spec, ["3.3"])["releases"][0]["error"])
        off, on = self.rows(text, ("8.0.1",))[0]["value"]["contexts"]
        self.assertEqual(off["stdout"], "\x1b[31mforced\x1b[0m\nambient\nnever\n")
        self.assertEqual(on["stdout"], "\x1b[31mforced\x1b[0m\n\x1b[34mambient\x1b[0m\nnever\n")
        for a, b in (
            ("True\n    render()", "get_color()\n    render()"),
            ("def render():", "def render():\n    side_effect()"),
            ("color=True", "file=somewhere"),
            ("render()", "render(something)"),
        ):
            self.assertFalse(public.infer(text.replace(a, b)))

    def test_fresh_context_statements_keep_call_and_context_colors_separate(self):
        code = """with click.Context(click.Command('tool')) as c:
    c.color = True
    click.secho('example',fg='green')
    c.color = False
    click.secho('example',fg='green')"""
        first, second = self.rows(code, ("8.5.1",))[0]["value"]["contexts"]
        self.assertIn("\x1b[32m", first["stdout"])
        self.assertEqual(second["stdout"], "example\n")
        forced = """with click.Context(click.Command('test'),color=False):
    click.echo(click.style('text',fg='blue'),color=True)"""
        self.assertIn("\x1b[34m", self.rows(forced, ("8.1.8",))[0]["value"]["contexts"][0]["stdout"])
        self.assertFalse(public.infer(forced.replace("color=False", "color=env()")))
        self.assertFalse(public.infer(forced.replace("click.Command('test')", "app")))
        self.assertFalse(public.infer(code.replace("c.color = False", "other.color = False")))

    def test_raw_bytes_are_compared_without_lossy_text_decoding(self):
        code = r"""click.echo(b'\xff',nl=False)
click.echo('hé')
click.echo(b'warning',err=True)"""
        for row in self.rows(code, ("3.3", "8.1.8")):
            self.assertEqual(bytes.fromhex(row["value"]["stdout_hex"]), b"\xffh\xc3\xa9\n")
            self.assertEqual(bytes.fromhex(row["value"]["stderr_hex"]), b"warning\n")
        early, changed = self.rows("click.secho(b'bytes',fg='green')", ("7.1.2", "8.1.8"))
        self.assertEqual(early, {"exception": "TypeError"})
        self.assertEqual(changed["value"]["stdout_hex"], b"bytes\n".hex())
        spec = self.plan(code)
        for wrong in ("0", "HH", "00" * 97, True):
            with self.assertRaises(ValueError):
                public.validate({**spec, "calls": [{**spec["calls"][0], "bytes_hex": wrong}]})

    def test_progress_entry_writes_without_running_a_clock_or_workload(self):
        text = "The progress bar should be visible on entering a context. On entering the bar should be displayed. Nothing is shown."
        case = public.infer(text)[0]
        self.assertEqual(case["spec"]["updates"], [])
        self.assertIn("one-step", case["limit"])
        before, missing, restored = self.rows(text, ("6.7", "7.1.2", "8.1.8"))
        self.assertIn("0%", before["value"]["output_on_entry"])
        self.assertEqual(missing["value"]["output_on_entry"], "")
        self.assertIn("0%", restored["value"]["output_on_entry"])
        self.assertFalse(public.infer(text.replace("Nothing is shown.", "")))
        self.assertFalse(public.infer(text + "\nwith click.progressbar(length=unknown) as b: pass"))

    def test_progress_update_count_and_pending_steps_are_observable(self):
        text = """with click.progressbar(length=5, update_min_steps=3) as bar:
    for index in range(5):
        bar.update(1)"""
        self.assertEqual(self.plan(text)["updates"], [1] * 5)
        old, later = self.rows(text, ("8.1.8", "8.5.1"))
        for row in (old, later):
            self.assertEqual(row["value"]["positions"], [0, 0, 0, 3, 3, 3])
        self.assertEqual(old["value"]["position_on_exit"], 3)
        self.assertEqual(later["value"]["position_on_exit"], 5)
        for before, after in [
            ("range(5)", "range(17)"),
            ("length=5", "length=size"),
            ("bar.update(1)", "bar.update(index)"),
            ("bar.update(1)", "other.update(1)"),
            ("bar.update(1)", "bar.update(1)\n        copy_file()"),
            ("update_min_steps=3", "width=0"),
            ("length=5", "length=5, file=other"),
        ]:
            with self.subTest(after=after):
                self.assertFalse(public.infer(text.replace(before, after)))

    def test_plain_title_inline_and_doctest_forms_are_grounded(self):
        expected = self.plan("repr(click.ClickException('bad'))")
        for report in (
            "Unexpected result\nrepr(click.ClickException('bad'))",
            "Unexpected result from `repr(click.ClickException('bad'))` after updating",
            ">>> import click\n>>> repr(click.ClickException('bad'))\n'another result'",
        ):
            self.assertEqual(self.plan(report), expected)
        self.assertFalse(public.infer("click = other\n\nrepr(click.ClickException('bad'))"))
        self.assertFalse(public.infer("from other import click\n\nrepr(click.ClickException('bad'))"))
        self.assertFalse(public.infer("app.option = click.Choice([1])"))

    def test_converter_context_is_data_without_an_application_callback(self):
        text = """context=click.Context(click.Command('tool'))
colors=click.Choice(['blue','red'], case_sensitive=False)
colors.convert('RED',None,context)"""
        for result in self.rows(text):
            self.assertEqual(result["value"], {"type": "str", "value": "'red'"})
        for other in (
            "{'command':'tool'}",
            "click.Context(cli)",
            "click.Context(click.Command('tool',callback=act))",
        ):
            self.assertFalse(public.infer(text.replace("click.Context(click.Command('tool'))", other)))
        spec = self.plan(text)
        self.assertEqual(spec["arguments"][2], {"command": "tool"})
        with self.assertRaises(ValueError):
            public.validate({**spec, "arguments": ["RED", None, {"command": "tool", "callback": "app"}]})

    def test_rgb_channels_are_bounded_and_keep_tuple_semantics(self):
        text = "click.secho('red',fg=(255,0,0),color=True)"
        before, after = self.rows(text)
        self.assertEqual(before, {"exception": "TypeError"})
        self.assertEqual(after["value"]["stdout"], "\x1b[38;2;255;0;0mred\x1b[0m\n")
        for rgb in ("[255,0,0]", "(255,0)", "(256,0,0)", "(1,2,-1)", "(True,0,0)", "channels()"):
            self.assertFalse(public.infer(text.replace("(255,0,0)", rgb)))

    def test_signature_defaults_are_primitive_and_preserve_order(self):
        row = self.rows("inspect.signature(click.echo)", ("8.1.8",))[0]["value"]
        self.assertEqual(row["parameters"], ["message", "file", "nl", "err", "color"])
        self.assertEqual(row["literal_defaults"]["nl"], True)
        self.assertIsNone(row["literal_defaults"]["file"])
        self.assertFalse(row["literal_defaults"]["err"])

    def test_equality_is_verified_against_an_exact_observation(self):
        data = {"package": "click", "report": {"body": "assert click.Path().path_type == 'Path'"}}
        item = service.plan(data)["candidates"][0]
        self.assertEqual(item["expected"]["value"], {"present": True, "value": "Path"})
        self.assertIn(item["expected"]["evidence"], data["report"]["body"])
        result = service.investigate(
            {**data, "id": item["id"], "confirmed": True, "versions": ["7.1.2", "8.1.8"]}
        )
        self.assertEqual(result["matching"], ["7.1.2"])

    def test_assertions_keep_type_and_do_not_infer_inequality_targets(self):
        samples = {
            "assert str(click.UsageError('what')) == 'what'": {"text": "what"},
            "assert 'blue' == click.Choice(['blue'])('blue')": {"type": "str", "value": "'blue'"},
            "assert click.BOOL('yes') == True": {"type": "bool", "value": "True"},
            "assert click.INT('2') == 2": {"type": "int", "value": "2"},
        }
        for source, expected in samples.items():
            self.assertEqual(public.infer(source)[0]["expected"]["value"], expected)
        for operator in ("!=", "is", "in"):
            source = "assert str(click.UsageError('bad')) " + operator + " 'bad'"
            self.assertNotIn("expected", public.infer(source)[0])
        self.assertNotIn("expected", public.infer("assert click.INT('3') == compute()")[0])
        block = "```python\nassert click.INT('1') == 1\n```\n"
        self.assertNotIn("expected", public.infer(block + block.replace("== 1", "== 2"))[0])
        numeric = block.replace("'1'", "1")
        boolean = block.replace("'1'", "True")
        self.assertEqual(len(public.infer(numeric + boolean)), 2)

    def test_opaque_or_environment_dependent_inputs_abstain(self):
        for text in (
            "click.Path(exists=True).convert('x',None,None)",
            "click.Path()('x')",
            "click.File('r')",
            "click.open_file('x')",
            "click.Context(app).args",
            "click.Context(click.Command('a',callback=fn)).args",
            "print(click.UsageError(get_text()))",
            "print(click.UsageError('x'),file=log)",
            "print(click.UsageError(f'{name}'))",
            "click.UsageError('x',ctx=object())",
            "click.Choice([x for x in choices])",
            "click.Choice(list(range(4)))",
            "click.Choice(['yes']).convert('yes',None,myctx)",
            "click.Choice(['yes']).call('yes')",
            "click.Choice(choices=[1], **opts)",
            "click.Choice([1],choices=[2])",
            "click.Choice([1] * 100000)",
            "click.DateTime(['%f%X%Z'])",
            "inspect.signature(click.launch)",
            "inspect.signature(click.Context.unknown)",
            "from other import UsageError\nprint(UsageError('x'))",
            "from click import *\nprint(UsageError('x'))",
            "import click as c\nc=other\nprint(c.UsageError('x'))",
            "click.echo(click.style('hello',fg='red'),file=target)",
            "Feature request\n\nclick.Choice([1,2])",
            "On Windows\n\nclick.Path().path_type",
            "Below a comment\n<!--\nclick.Choice([1,2])\n-->",
            "click.Choice([1])" + " " * 32000,
        ):
            with self.subTest(text=text[:120]):
                self.assertFalse(public.infer(text))

    def test_forged_receipts_cannot_expand_the_instruction_set(self):
        base = self.plan("click.Path().path_type")
        output = self.plan("click.echo(click.style('yes', bold=True))")
        valid_call = output["calls"][0]
        for spec in (
            {**base, "attribute": "__dict__"},
            {**base, "attribute": "convert"},
            {**base, "symbol": "other.Path"},
            {**base, "kwargs": {"path_type": "callable"}},
            {**base, "symbol": "File"},
            {**base, "kwargs": {"exists": 1}},
            {
                "action": "public_api",
                "function": "type_method",
                "symbol": "Path",
                "args": [],
                "kwargs": {},
                "method": "convert",
                "arguments": ["file", None, None],
                "named": {},
            },
            {"action": "public_api", "function": "signature", "symbol": "Context", "method": "__init__"},
            {
                "action": "public_api",
                "function": "exception",
                "symbol": "ClickException",
                "args": ["item"],
                "kwargs": {},
                "display": "launch",
            },
            {**output, "contexts": [False, False]},
            {**output, "contexts": [1]},
            {**output, "calls": [valid_call] * 11},
            {**output, "calls": [{**valid_call, "options": {"file": "out"}}]},
            {**output, "calls": [{**valid_call, "style": {"reset": {}}}]},
            {**output, "calls": [{**valid_call, "kind": "launch"}]},
            {**base, "function": []},
            {**base, "constructor": "thing"},
        ):
            with self.subTest(spec=spec), self.assertRaises(ValueError):
                public.measure(spec)

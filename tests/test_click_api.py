"""Direct Click operations, bounded input evidence and historical compatibility."""

from __future__ import annotations

import json
import unittest

from stillbroken.lab import click_api as api
from stillbroken.lab import click_cases
from stillbroken.lab.engine import run


class ClickAPITests(unittest.TestCase):
    def plan(self, text):
        cases = api.infer(text)
        self.assertTrue(cases, text)
        for c in cases:
            self.assertEqual(c["spec"]["action"], "api")
            for fragment in c["evidence"]:
                self.assertIn(fragment, text)
            click_cases.validate(json.loads(json.dumps(c["spec"])))
        return cases[0]["spec"]

    def observe(self, text, versions=("7.1.2", "8.2.0")):
        result = run("click", self.plan(text), list(versions))
        rows = result["releases"]
        self.assertEqual(result["observed"], len(rows), [r["error"] for r in rows])
        return [r["result"] for r in rows]

    def test_top_level_exports_do_not_admit_other_modules_or_attributes(self):
        for text in [
            "ImportError: cannot import name 'HelpOption' from 'click'",
            "AttributeError: module 'click' has no attribute 'HelpOption'",
            "Click drops `click.HelpOption` in my CLI",
        ]:
            spec = self.plan(text)
            self.assertEqual(spec["symbol"], "HelpOption")
        before, after = self.observe(text, ("8.1.8", "8.2.0"))
        self.assertTrue(before["value"]["exported"])
        self.assertFalse(after["value"]["exported"])
        self.assertEqual(click_cases.infer(text)[0]["spec"], spec)
        for unsafe in ["click.something", "__init__", "os", "core", "launch", "edit", "contextmanager"]:
            with self.subTest(unsafe), self.assertRaises(ValueError):
                api.validate({**spec, "symbol": unsafe})

    def test_declared_submodule_is_part_of_the_export_check(self):
        text = "ImportError: cannot import name 'get_terminal_size' from 'click.termui'"
        self.assertEqual(self.plan(text)["symbol"], "termui.get_terminal_size")
        renamed = "click.exceptions.Exit isn't re-exported as click.Exit"
        self.assertEqual(self.plan(renamed)["symbol"], "Exit")
        old, new = self.observe(text, ("8.0.4", "8.1.3"))
        self.assertTrue(old["value"]["exported"])
        self.assertFalse(new["value"]["exported"])
        for origin in ("other.termui", "click.utils", "click._compat", "click.termui.tools"):
            self.assertFalse(api.infer(text.replace("click.termui", origin)))
        self.assertFalse(api.infer("partially initialized module 'click' has no attribute 'Group'"))
        self.assertFalse(api.infer("A value is missing from click.Option."))
        self.assertFalse(api.infer("click.batch([1], 2)"))
        self.assertFalse(api.infer("from click import batch\nbatch([1], 2)"))
        self.assertFalse(api.infer("from click.exceptions import echo\necho('x')"))

    def test_missing_metadata_api_and_error_are_different_observations(self):
        text = """Missing name in metadata
class TypeForTests(click.ParamType):
    pass

TypeForTests().to_info_dict()"""
        spec = self.plan(text)
        self.assertEqual(spec, {"action": "api", "function": "unnamed_type"})
        old, broken, fixed = run("click", spec, ["7.1.2", "8.0.4", "8.1.8"])["releases"]
        self.assertIn("lacks an API", old["error"])
        self.assertEqual(broken["result"], {"exception": "AttributeError"})
        self.assertEqual(fixed["result"]["value"]["name"], "Unnamed")
        self.assertFalse(api.infer(text.replace("pass", "name = 'present'")))
        self.assertFalse(api.infer(text.replace("TypeForTests()", "SomethingElse()")))

    def test_resource_exception_details_are_observed_by_a_recorder(self):
        text = """Exception information is missing on cleanup.
def __exit__(self, kind, error, trace):
    report(kind, error, trace)
raise ValueError()
ctx.with_resource(Service())"""
        self.assertEqual(self.plan(text), {"action": "api", "function": "resource_exit"})
        old, new = self.observe(text, ("8.1.8", "8.5.1"))
        for flag in ("received_type", "received_exception", "received_traceback"):
            self.assertFalse(old["value"][flag])
            self.assertTrue(new["value"][flag])
        self.assertTrue(old["value"]["exit_called"] and new["value"]["exit_called"])
        self.assertFalse(api.infer(text.replace("raise ValueError()", "")))

    def test_implicit_return_in_documentation_is_independent_of_click(self):
        text = """ctx.obj is None after this assignment.
```python
def __enter__(self):
    self.size = foo()

ctx.obj = ctx.with_resource(Thing(x))
```"""
        self.assertFalse(api.infer(text))
        self.assertFalse(api.infer(text.replace("self.size = foo()", "return self")))

    def test_progressbar_positions_are_separate_from_consumption(self):
        text = """Does not advance on next.
values = list(range(4))
with click.progressbar(values) as progress:
    for index in values:
        next(progress)"""
        original, later = self.observe(text, ("6.7", "7.1.2"))
        missing = run("click", self.plan(text), ["7.0"])["releases"][0]
        self.assertIn("lacks an API", missing["error"])
        self.assertEqual(original["value"]["next"], {"consumed": 4, "position": 4})
        self.assertEqual(later["value"]["next"], {"consumed": 4, "position": 0})
        self.assertEqual(later["value"]["iteration"], {"consumed": 4, "position": 4})
        for other in ("0", "10000000", "foo()"):
            self.assertFalse(api.infer(text.replace("(4)", "(" + other + ")")))
        self.assertFalse(api.infer(text.replace("next(progress)", "next(values)")))
        self.assertFalse(api.infer(text + "\n        progress.update(1)"))

    def test_group_registration_without_calling_the_command(self):
        text = """AssertionError with command_class
class Action(click.Command):
    pass
class Root(click.Group):
    command_class = Action

@click.group(cls=Root)
def group():
    pass
@group.command
def run():
    issue_code()"""
        spec = self.plan(text)
        self.assertEqual(spec, {"action": "api", "function": "custom_command_class"})
        before, after = self.observe(text, ("8.1.3", "8.1.8"))
        self.assertEqual(before["value"], {"exception": "AssertionError"})
        self.assertTrue(after["value"]["registered"])
        self.assertTrue(after["value"]["uses_command_class"])
        self.assertFalse(api.infer(text.replace("command_class = Action", "command_class = Another")))
        self.assertFalse(api.infer(text.replace("@group.command", "@group.command()")))

    def test_chained_context_identity_keeps_decorator_order(self):
        text = """A different object is passed on the second command.
as_list = click.make_pass_decorator(list, ensure=True)
as_dict = click.make_pass_decorator(dict, ensure=True)
@click.group(chain=True)
@as_list
@as_dict
def root(a, b):
    pass
@root.command()
@as_list
@as_dict
def first(a, b):
    pass
@root.command()
@as_list
@as_dict
def second(a, b):
    pass"""
        short, normal = self.observe(text, ("5.1", "8.1.3"))
        self.assertEqual(short["value"]["argument_types"], [["dict"]] * 3)
        self.assertIsNone(short["value"]["children_share_list"])
        self.assertTrue(normal["value"]["children_share_dictionary"])
        self.assertFalse(normal["value"]["children_share_list"])
        reversed_text = text.replace("@as_list\n@as_dict", "@as_dict\n@as_list")
        reversed_result = self.observe(reversed_text, ("8.1.3",))[0]["value"]
        self.assertFalse(reversed_result["children_share_dictionary"])
        self.assertTrue(reversed_result["children_share_list"])
        self.assertFalse(api.infer(text.replace("list, ensure=True", "Application, ensure=True")))
        self.assertFalse(api.infer(text.replace("@as_list", "@other", 1)))

    def test_signature_uses_the_method_named_in_the_error(self):
        text = "My command now fails\nTypeError: Option.make_metavar() missing 1 required positional argument: 'ctx'"
        before, after = self.observe(text)
        self.assertEqual(before["value"]["required"], [])
        self.assertEqual(after["value"]["required"], ["ctx"])
        self.assertEqual(api.infer(text.replace("Option.", "Module.")), [])

    def test_command_collection_callback_order(self):
        text = "CommandCollection never calls the source group callback"
        for row in self.observe(text):
            self.assertEqual(row, {"value": {"exit_code": 0, "callbacks": ["child"]}})

    def test_missing_command_usage_is_separate_from_explicit_help(self):
        text = """Unexpected exit code on usage
$ admin-tool
Usage: admin-tool [OPTIONS] COMMAND [ARGS]...
Commands:
  copy
$ echo $?
0"""
        results = self.observe(text, ("3.3", "6.7", "8.1.8", "8.2.0"))
        self.assertEqual([r["value"]["without_arguments"]["exit_code"] for r in results], [0, 0, 0, 2])
        for r in results:
            self.assertEqual(r["value"]["explicit_help"], {"exit_code": 0, "usage_shown": True})
            self.assertTrue(r["value"]["without_arguments"]["usage_shown"])
        self.assertFalse(api.infer(text.replace("Usage: admin-tool", "Usage: other")))
        self.assertFalse(api.infer(text + "\nno_args_is_help=False"))
        self.assertFalse(api.infer(text.replace("$ echo $?", "$ other\n$ echo $?")))

    def test_mixing_keyword_on_invoke_and_on_constructor_differ(self):
        text = """Unexpected runner failure
runner = CliRunner()
runner.invoke(check, ["color"], mix_stderr=False, catch_exceptions=False)
TypeError: got an unexpected keyword argument 'mix_stderr'"""
        self.assertEqual(self.plan(text)["function"], "invoke_streams")
        a, b = self.observe(text, ("7.0", "7.1.2"))
        self.assertEqual(a["value"]["exit_code"], 0)
        self.assertEqual(b["exception"], "TypeError")
        self.assertEqual(api.infer(text.replace("CliRunner()", "CliRunner(mix_stderr=False)")), [])
        self.assertEqual(api.infer(text.replace("mix_stderr=False", "mix_stderr=read_config()")), [])

    def test_distinguish_stream_identity_from_output_text(self):
        text = "CliRunner uses the same stdout and stderr stream objects, they are identical."
        a, b = self.observe(text)
        self.assertTrue(a["value"]["same_stream"])
        self.assertFalse(b["value"]["same_stream"])
        for row in (a, b):
            self.assertTrue(row["value"]["stdout_replaced"] and row["value"]["stderr_replaced"])

    def test_read_then_confirm_uses_the_literal_pipe(self):
        text = """The application aborts:
data = click.get_text_stream('stdin').read()
if click.confirm("Save?"):
    print(data)
`echo 'plain' | python3 demo.py`"""
        for r in self.observe(text):
            self.assertEqual(r["value"]["stdin_read"], "plain\n")
            self.assertEqual(r["value"]["exception"], "Abort")
        self.assertFalse(api.infer(text.replace("plain", "$VALUE")))
        self.assertFalse(api.infer(text.replace("echo 'plain'", "cat input")))

    def test_hidden_input_is_blank_and_stops_at_eof(self):
        text = """Both replies are empty. Press ENTER twice.
click.prompt('Question', hide_input=True, default='', confirmation_prompt=True)"""
        broken, recovered = self.observe(text, ("8.0.3", "8.1.8"))
        self.assertNotIn("accepted_empty", broken["value"])
        self.assertTrue(recovered["value"]["accepted_empty"])
        spec = self.plan(text)
        for change in [{"input": "an answer\n"}, {"read_first": True}, {"input": "\n" * 20}]:
            with self.assertRaises(ValueError):
                api.validate({**spec, **change})
        self.assertFalse(api.infer(text.replace("default=''", "default='private'")))

    def test_prompt_err_writes_go_to_distinct_memory_streams(self):
        text = """Stdout contains spaces when hitting enter.
click.prompt("Q", err=True)"""
        a, b = self.observe(text, ("8.0.1", "8.5.1"))
        self.assertEqual(a["value"]["stdout"], "  ")
        self.assertEqual(b["value"]["stdout"], "")
        for row in (a, b):
            self.assertIn("Q", row["value"]["stderr"])

    def test_prompt_processor_is_a_counter_only(self):
        text = """The processor is not called on my default.
def custom(value):
    raise RuntimeError("Never called")
value = click.prompt("N", default=2, value_proc=custom)
N [2]: 2
N [2]:"""
        a, b = self.observe(text)
        self.assertEqual(a["value"]["explicit"]["count"], 1)
        self.assertEqual(a["value"]["accept_default"]["count"], 0)
        self.assertEqual(b["value"]["accept_default"]["count"], 1)
        self.assertNotIn("custom", json.dumps(self.plan(text)))
        self.assertFalse(api.infer(text.replace("N [2]: 2", "")))

    def test_confirmation_option_captures_prompt_at_eof(self):
        text = """@click.confirmation_option(help='Proceed with conversion?')
But the prompt is different."""
        self.assertEqual(self.plan(text)["function"], "confirmation_option")
        self.assertIn("continue", self.observe(text)[0]["value"]["stdout"])

    def test_yield_probe_omits_user_bodies(self):
        text = """The statement after yield never runs
@contextmanager
def start():
    print("enters")
    yield
    print("finished")
@click.command()
def stop():
    print("app")
with start():
    stop()"""
        result = self.observe(text)[0]["value"]
        self.assertEqual(result["order"], ["enter", "callback"])
        self.assertEqual(result["exception"], "SystemExit")
        self.assertFalse(api.infer(text.replace("yield\n", "yield record\n")))

    def test_command_name_uses_fixed_callable(self):
        result = self.observe("@click.command() drops the __name__ attribute")[0]["value"]
        self.assertEqual(result["original"], "sample_command")
        self.assertIsNone(result["wrapped_name"])

    def test_explicit_marker_and_an_unavailable_api(self):
        spec = self.plan("""Click strips the double-dash '--'.
If I enable allow_interspersed_args and enable ignore_unknown_options
the marker is missing from click.UNPROCESSED.""")
        result = run("click", spec, ["3.3", "4.1", "8.5.1"])
        self.assertEqual(result["observed"], 2)
        early, *rows = result["releases"]
        self.assertIsNone(early["result"])
        self.assertIn("lacks an API", early["error"])
        for row in rows:
            seen = row["result"]["value"]
            self.assertFalse(seen["with_separator"]["flag"])
            self.assertEqual(seen["with_separator"]["values"], ["--example"])
            self.assertTrue(seen["without_separator"]["flag"])

    def test_echo_style_and_literal_exception_are_separate(self):
        self.assertEqual(
            self.observe("click.echo('line',err=True,nl=False)")[0]["value"],
            {"stdout": "", "stderr": "line"},
        )
        for name in ("secho", "style"):
            text = (
                "click." + name + "('bright', bold=True" + (", color=True" if name == "secho" else "") + ")"
            )
            data = self.observe(text)[0]["value"]
            self.assertIn("\x1b[", data.get("text") or data.get("stdout"))
        value = self.observe("click.unstyle('\\x1b[1mword\\x1b[0m')")[0]["value"]
        self.assertEqual(value["text"], "word")
        text = "stdout or stderr?\nraise click.ClickException('missing item')"
        result = self.observe(text)[0]["value"]
        self.assertEqual(result["stdout"], "")
        self.assertEqual(result["stderr"], "Error: missing item\n")
        text = """Error in styled exception
e = click.ClickException(click.style("A", fg="red") + " problem")
assert "A problem" in str(e) # fails"""
        self.assertFalse(api.infer(text.replace("str(e)", "str(other)")))
        message = self.observe(text)[0]["value"]
        self.assertEqual(message["message"], message["str"])
        self.assertIn("\x1b[", message["str"])

    def test_plain_utilities_and_unchanged_literal_assignments(self):
        text = """Broken batching
from click.core import batch as chunks
data = [1,2,3]
size = 2
out = chunks(data, size)"""
        self.assertEqual(self.observe(text)[0]["value"]["batches"], [[1, 2]])
        for stmt in ("data.append(4)", "data = get_data()", "data = [0]"):
            self.assertFalse(api.infer(text.replace("size = 2", stmt + "\nsize = 2")))
        text = "from click.utils import make_default_short_help\nmake_default_short_help(None)"
        self.assertEqual(self.observe(text)[0], {"exception": "AttributeError"})
        self.assertEqual(
            self.observe("click.wrap_text('apple mango', 8)")[0]["value"]["text"], "apple\nmango"
        )

    def test_literal_output_calls_in_doctests_and_fences(self):
        plain = self.plan("click.echo()")
        for wrapped in (
            "```python\nimport click\nclick.echo()\n```",
            ">>> import click as tool\n>>> tool.echo()",
            "from click.utils import echo as send\nsend()",
        ):
            self.assertEqual(self.plan(wrapped), plain)
        self.assertEqual(self.observe("click.echo()")[0]["value"]["stdout"], "\n")
        self.assertFalse(api.infer("import click.core as c\nc.echo('sample')"))
        self.assertFalse(api.infer("import click as c\nc = other\nc.echo('sample')"))
        self.assertFalse(api.infer("click.style()"))

    def test_color_separates_exception_rendering_from_normal_output(self):
        text = """ctx.color is ignored by the exception handler
class Notice(click.ClickException):
    def format_message(self):
        return click.style(self.message, fg='blue')

ctx.color = True
raise Notice('stop')"""
        self.assertNotIn("Notice", json.dumps(self.plan(text)))
        previous, subsequent = self.observe(text, ("7.1.2", "8.1.8"))
        for row in (previous, subsequent):
            self.assertEqual(
                row["value"]["default"], {"exit_code": 1, "stdout": "stop\n", "stderr": "Error: stop\n"}
            )
            self.assertIn("\x1b[", row["value"]["context_color_true"]["stdout"])
        self.assertNotIn("\x1b[", previous["value"]["context_color_true"]["stderr"])
        self.assertIn("\x1b[", subsequent["value"]["context_color_true"]["stderr"])
        for before, after in [
            ("fg='blue'", "fg=choose()"),
            ("self.message", "self.other"),
            ("ctx.color = True", "ctx.color = maybe"),
            ("raise Notice", "raise Other"),
        ]:
            self.assertFalse(api.infer(text.replace(before, after)))

    def test_reject_unrelated_claims_opaque_arguments_and_feature_requests(self):
        for text in [
            "Please add more options\nclick.echo('sample')",
            "On Windows click.secho fails\nclick.secho('sample')",
            "AttributeError: module 'other' has no attribute 'HelpOption'",
            "CommandCollection invokes source group callbacks",
            "CliRunner stdout and stderr display the same output.",
            "click.command() preserves the __name__ attribute",
            "click.echo fails\nimport other as click\nclick.echo(123)",
            "click.echo fails\nfrom other import click\nclick.echo(123)",
            "cli fails\n@click.command()\ndef sample():\n    click.echo('log')",
            "click.echo(invoke())",
            "click.echo(f'{dynamic}')",
            "click.echo('sample',file=open_file())",
            "click.style('okay',bold=true)",
            "click.prompt('N')",
            "click.prompt('N',value_proc=my_function)\nHit Enter",
            "click.confirm('N')\nReadline erases my input after hitting enter.",
            "click.wrap_text('x', width=-1)",
            "click.core.batch([1],0)",
            "click.core.batch([1],1000000)",
            "click.core.batch([1],*sizes)",
            "click = other\nclick.style('text')",
            "click.style('text', **opts)",
            "click.echo('sample', color=True, color=False)",
            "<!--\nclick.echo('internal')\n-->",
            "click.style('abc')" + " " * 32000,
        ]:
            with self.subTest(text=text[:140]):
                self.assertFalse(api.infer(text))

    def test_forged_proposals_fail_before_loading_click(self):
        for spec in [
            {},
            {"function": "import", "value": "somewhere", "options": {}},
            {"function": "public_export", "symbol": "not_a_click_symbol"},
            {"function": "public_export", "symbol": "Exit", "argument": False},
            {"function": "metavar_signature", "symbol": "Group.anything"},
            {"function": "invoke_streams", "mix_stderr": "False"},
            {"function": "echo", "value": "test", "options": {"file": "out.log"}},
            {"function": "batch", "value": [1], "options": {"batch_size": True}},
            {"function": "batch", "value": [1], "options": {"batch_size": 40}},
            {"function": "group_exit", "program": "--option"},
            {"function": "wrap_text", "value": "test", "options": {"width": 0}},
            {"function": "prompt", "value": "name", "input": "a\n" * 20, "options": {}},
            {"function": "style", "value": "x", "options": {"fg": 100000}},
            {"function": "after_yield", "post_yield": "anything"},
            {"function": "source_callback", "commands": []},
            {"function": "public_export", "symbol": "utils.edit"},
            {"function": "resource_exit", "manager": "MyClass"},
            {"function": "custom_command_class", "class": "MyRoot"},
            {"function": "passed_objects", "outer": "application"},
            {"function": "next_progress", "steps": 33},
            {"function": "next_progress", "steps": True},
            {"function": []},
            {"function": False},
        ]:
            with self.subTest(spec), self.assertRaises(ValueError):
                api.measure({"action": "api", **spec})

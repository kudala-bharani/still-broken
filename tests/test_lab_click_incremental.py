"""Synthetic reports for the partial Click declaration reader."""

from __future__ import annotations

import json
import unittest

from stillbroken.lab import click_cases, click_introspection
from stillbroken.lab.click_incremental import infer


def inline(s):
    return chr(96) + s + chr(96)


class IncrementalTests(unittest.TestCase):
    def examples(self, text, count=1):
        proposals = infer(text)
        self.assertEqual(len(proposals), count, proposals)
        for item in proposals:
            spec = item["spec"]
            packed = json.dumps(spec, ensure_ascii=False, separators=(",", ":"))
            self.assertLessEqual(len(packed.encode()), 4096)
            click_cases.validate(json.loads(packed))
            self.assertTrue(item["limit"] and item["summary"])
            self.assertLessEqual(sum(map(len, item["evidence"])), 1536)
            self.assertTrue(all(quote and quote in text for quote in item["evidence"]))
        return [item["spec"] for item in proposals]

    def test_alias_proof_and_keyword_error_select_one_signature(self):
        issue = """Wrong keyword for a long option
from click import command as run, option as opt
@run()
@opt("--qty", "--quantity", "quantity")
def accepted(quantity): ...
@run()
@opt(
    "--qty",
    "--quantity",
)
def broken(quantity):
    print quantity
TypeError: broken() got an unexpected keyword argument 'qty'
"""
        (spec,) = self.examples(issue)
        self.assertEqual(spec["param"]["decls"], ["--qty", "--quantity"])
        self.assertEqual(spec["callback_key"], "quantity")
        self.assertIn("from click import command as run, option as opt", infer(issue)[0]["evidence"])
        for mutation in ("opt = fake", "def opt():", "from user import opt"):
            self.examples(issue + "\n" + mutation, 0)

    def test_unrelated_keyword_does_not_explain_option(self):
        text = """Error in application
@click.option("--qty", "--quantity")
def save(quantity):
TypeError: another() got an unexpected keyword argument 'qty'"""
        self.examples(text, 0)
        self.examples(text.replace("another()", "save()").replace("'qty'", "'other'"), 0)
        self.examples(
            text.replace('quantity")', 'quantity",callback=custom)').replace("another()", "save()"), 0
        )

    def test_inline_and_constructor_with_ambiguous_names(self):
        for expr in ('@click.option("--9foo")', 'click.Option(["--9foo"])'):
            issue = "Setup failed on " + inline(expr) + ". TypeError: Could not determine name for option."
            (spec,) = self.examples(issue)
            self.assertEqual(spec["operation"], "name")
            self.examples(issue.replace("for option", "for argument"), 0)
        issue = "Name changed\nimport click as c\nparam = c.Option(['--id','--entry-id'])\n"
        issue += "I got " + inline("id") + " instead of " + inline("entry_id")
        (spec,) = self.examples(issue)
        self.assertEqual(spec["param"]["decls"], ["--id", "--entry-id"])

    def test_implicit_generated_name_requires_discrepancy(self):
        issue = """Generated command name changed
@click.command()
def view_logs_cmd():
    app_work()
The generated name changed from 'view-logs-cmd' to 'view-logs'."""
        (spec,) = self.examples(issue)
        self.assertEqual(spec["operation"], "command_name")
        self.assertFalse(spec["bare"])
        self.examples(issue.replace("command()", "command('explicit')"), 0)
        self.examples(issue.replace("Generated command name changed", "Propose command naming change"), 0)
        self.examples(issue.replace("view-logs", "other"), 0)
        self.examples(issue.replace("@click.command()", "@unrelated.command"), 0)
        for bad in ("x.y", "_private", "class", [], {"x": 1}, False, "a" * 65):
            with self.assertRaises(ValueError):
                click_introspection.validate({**spec, "symbol": bad})
        for key in ("kind", "bare", "child"):
            with self.assertRaises(ValueError):
                click_introspection.validate({**spec, key: 0})

    def test_setup_only_uses_checked_literal_shapes(self):
        text = """Option declaration fails
@click.command()
@click.option('-a','--all', nargs=-1)
TypeError: nargs=-1 is not supported for options."""
        (spec,) = self.examples(text)
        self.assertEqual(spec["action"], "contract")
        self.assertEqual(spec["operation"], "declaration")
        self.assertFalse(spec["path"])
        for invalid in ("nargs=0.5", "nargs=120", "nargs=-1, callback=handler", "nargs=settings()"):
            self.examples(text.replace("nargs=-1", invalid), 0)
        self.examples(text.replace("TypeError: nargs=-1", "TypeError: unknown"), 0)

    def test_prompt_and_controls_remain_separate(self):
        text = """Unexpected splitting of prompt input
import click as c
@c.command()
@c.option("-t","--tag", multiple=True,prompt=True)
def run(tag):
    print tag
run.main(auto_envvar_prefix="BLOG")

$ python3 demo.py -tred -tblue
$ python3 demo.py
Tag [()]: red blue
$ BLOG_TAG='red blue' python3 demo.py
"""
        answer, env, flags = self.examples(text, 3)
        self.assertEqual(answer["invoke"]["input"], "red blue\n")
        self.assertEqual(answer["argv"], [])
        self.assertEqual(env["invoke"]["env"], {"BLOG_TAG": "red blue"})
        self.assertEqual(flags["argv"], ["-tred", "-tblue"])
        self.assertTrue(all(row["invoke"]["auto_envvar_prefix"] == "BLOG" for row in (answer, env, flags)))
        self.examples(text.replace("Tag [()]", "Unrelated"), 0)
        self.examples(text.replace("multiple=True", "multiple=dynamic()"), 0)
        self.examples(text.replace("BLOG_TAG", "OTHERTAG"), 2)
        self.examples(text.replace("\n", "\r\n"), 3)

    def test_literal_omitted_default_without_a_function_body(self):
        text = """Wrong default when the option is omitted
@click.command()
@click.option("--bounds", type=int, nargs=2, default=(3, 9))
"""
        (spec,) = self.examples(text)
        self.assertEqual(spec["command"]["params"][0]["attrs"]["default"], {"tuple": [3, 9]})
        self.assertEqual(spec["argv"], [])
        self.examples(text.replace("is omitted", "is supplied"), 0)
        self.examples(text.replace("(3, 9)", "get_bounds()"), 0)
        self.examples(text.replace("type=int", "type=int, envvar='BOUNDS'"), 0)

    def test_absent_group_operands_need_echoed_first_name(self):
        issue = """Usage text wraps incorrectly
Usage: tool team_admin add [OPTIONS] USER AUTH
                                 R
                                 O
                                 L
                                 E
Error: Missing argument "user".
@click.group()
def root(): ...
@root.group()
def team_admin(): ...
@team_admin.command()
@click.argument('user')
@click.argument('auth')
@click.argument('role')
def add(user, auth, role):
"""
        (spec,) = self.examples(issue)
        self.assertEqual(spec["argv"], ["team_admin", "add"])
        self.assertEqual(spec["command"]["commands"][0]["name"], "team_admin")
        for mutation in (
            issue.replace("USER", "OTHER"),
            issue.replace("user", "unknown"),
            issue.replace("role", "tag"),
            issue.replace("@team_admin.command()", "@other.command()"),
        ):
            self.examples(mutation, 0)

    def test_usage_and_error_cross_confirm_one_operand(self):
        issue = """Wrong spelling in error messages
Usage: project view [OPTIONS] MODULE
Try 'project view --help' for help.
Error: Missing argument 'module'."""
        (spec,) = self.examples(issue)
        self.assertEqual(spec["argv"], ["view"])
        self.assertEqual(spec["command"]["commands"][0]["params"][0]["decls"], ["module"])
        for mutation in (
            issue.replace("MODULE", "PROJECT"),
            issue.replace("MODULE", "MODULE EXTRA"),
            issue.replace("Try ", "Look "),
            issue.replace("module", "MODULE"),
            issue.replace("view --help", "show --help"),
        ):
            self.examples(mutation, 0)

    def test_shared_destinations_skip_converters(self):
        issue = """Argument collides with option destination
@click.argument("out",required=False,type=click.Path(file_okay=False))
@click.option("-o","--result","out",type=click.Path(file_okay=False))
def build(out):
$ python -m project -o archive
None"""
        (spec,) = self.examples(issue)
        self.assertEqual(spec["action"], "parse")
        self.assertEqual(spec["argv"], ["-o", "archive"])
        self.assertNotIn("Path", json.dumps(spec))
        for mutation in (
            issue.replace("click.Path", "outside.Path"),
            issue.replace("file_okay=False", "file_okay=read()"),
            issue.replace(',"out",type=', ',"other",type='),
            issue.replace("-o archive", "--mystery archive"),
        ):
            self.examples(mutation, 0)

    def test_never_borrow_failures_from_an_unreadable_launch(self):
        text = """Incorrect argument handling
@click.command()
@click.option("-n", type=int)
def run(n): ...
run()
$ python app.py -n 4
4
other prompt $ python app.py -n *
Usage: app.py [OPTIONS]
Error: Invalid value for '-n': bad"""
        self.examples(text, 0)
        self.examples(text.replace("4\n4\nother prompt $ python app.py -n *", "bad"), 1)
        self.examples(
            text.replace("4\n4\nother prompt $ python app.py -n *", "bad").replace(
                "Usage: app", "Usage: other"
            ),
            0,
        )

    def test_shell_parser_handles_groups_but_rejects_other_callbacks(self):
        text = """Unexpected integer error
@click.group()
def run(): ...
@run.command()
@click.option('--limit', type=int)
def search(limit):
$ python app.py search --limit blank
Usage: app.py search [OPTIONS]
Error: Invalid value for '--limit': blank"""
        (spec,) = self.examples(text)
        self.assertEqual(spec["argv"], ["search", "--limit", "blank"])
        self.examples(text.replace("type=int", "type=int, callback=validate"), 0)
        self.examples(text.replace("type=int", "type=custom"), 0)
        self.examples(text.replace("run.command()", "other.command()"), 0)

    def test_direct_sibling_call_requires_exact_work_and_launch(self):
        text = """Unexpected extra argument
@click.command()
def start(): ...
@click.command()
def rerun():
    return start()

root.add_command(start)
root.add_command(rerun)
root()
When running console.py rerun
Usage: console.py [OPTIONS]
Error: Got unexpected extra argument (rerun)"""
        (spec,) = self.examples(text)
        self.assertEqual(spec["target"], "start")
        for mutation in (
            text.replace("return start()", "return start(extra)"),
            text.replace("console.py rerun", "console.py stop"),
            text.replace("root.add_command(start)", "other.add_command(start)"),
            text.replace("root()", "root(args=args)"),
        ):
            self.examples(mutation, 0)

    def test_ipython_entry_mode_and_duplicate_kwargs(self):
        text = """SystemExit on help
> In [4]: @click.command()
>    ...: def launch():
>    ...:     print("omitted")
> In [5]: launch.main(["--help"], standalone_mode=False)
> SystemExit: 0"""
        (spec,) = self.examples(text)
        self.assertEqual(spec["operation"], "entry")
        self.assertEqual(spec["request"]["invoke"], {"standalone_mode": False})
        self.assertEqual(spec["request"]["argv"], ["--help"])
        for mutation in (
            text.replace('["--help"]', "get_argv()"),
            text.replace("False", "False, standalone_mode=True"),
            text.replace("launch.main", "different.main"),
        ):
            self.examples(mutation, 0)
        for forbidden in ("input", "env", "callback", "auto_envvar_prefix"):
            req = spec["request"]
            with self.assertRaises(ValueError):
                click_introspection.validate(
                    {**spec, "request": {**req, "invoke": {**req["invoke"], forbidden: "extra"}}}
                )

    def test_callable_is_replaced_by_constant_marker_in_help_only(self):
        text = """Wrong default label in help
@click.option("--day",default=lambda: source(), show_default=True)
$ tool --help
  --day TEXT  [default: <function <lambda> at 0x123>]"""
        (spec,) = self.examples(text)
        self.assertEqual(spec["marker"], "lambda")
        self.assertNotIn("source", json.dumps(spec))
        self.examples(text.replace("lambda:", "lambda arg:"), 0)
        self.examples(text.replace("  --day TEXT", "  --another TEXT"), 0)
        self.examples(text.replace("show_default=True", "show_default=False"), 0)
        self.examples(text.replace("<lambda>", "(dynamic)"), 0)

    def test_translation_and_path_are_never_invoked(self):
        issue = '''Embedded newlines in help
@click.option(
    "--dest",
    type=click.Path(exists=True),
    help=_("""first line
        second line"""))
$ tool --help
  --dest PATH  first line
               second line
'''
        (spec,) = self.examples(issue)
        attrs = spec["param"]["attrs"]
        self.assertEqual(attrs, {"metavar": "PATH", "help": "first line\n        second line"})
        self.examples(issue.replace("help=_(", "help=transform("), 0)
        self.examples(issue.replace("exists=True", "exists=True, exists=False"), 0)
        self.examples(issue.replace("exists=True", '"raw-data"'), 0)
        self.examples(issue.replace(" PATH ", " OTHER "), 0)
        for bad in ("Path", "File", "click.File", "imported.Name"):
            with self.assertRaises(ValueError):
                click_introspection.validate(
                    {**spec, "param": {**spec["param"], "attrs": {**attrs, "type": bad}}}
                )

    def test_optional_probe_only_constructs_builtin_optional(self):
        text = """Type parameter error
from typing import Optional
@click.option("--limit", type=Optional[int], default=None)
AttributeError: __name__"""
        (spec,) = self.examples(text)
        self.assertEqual(spec["marker"], "optional_int")
        self.examples(text.replace("Optional[int]", "Optional[project.T]"), 0)
        self.examples(text.replace("from typing import Optional", "from other import Optional"), 0)
        self.examples(
            text.replace("from typing import Optional", "from typing import Optional\nint = custom"), 0
        )
        self.examples(text.replace("AttributeError: ", ""), 0)
        for bad in (
            None,
            {},
            False,
            {"action": "declaration"},
            {**spec, "marker": "optional_path"},
            {**spec, "callback": "extra"},
            {**spec, "argv": []},
        ):
            with self.assertRaises(ValueError):
                click_introspection.validate(bad)

    def test_unsupported_and_sensitive_examples_abstain(self):
        issue = "TypeError: Could not determine name for option\n@click.option('--4g')"
        self.examples(issue)
        for value in (
            None,
            1,
            {},
            [],
            False,
            "",
            "x" * 32001,
            "x\0x",
            "Feature request\n" + issue,
            "Windows terminal\n" + issue,
            "Shell completion\n" + issue,
            "click.option = custom\n" + issue,
            "from custom import click\n" + issue,
            issue[:-1],
            issue.replace("'--4g'", "read()"),
        ):
            self.examples(value, 0)

    def test_help_blockquote_marker_inside_literal_is_preserved(self):
        text = """Wrong newline wrapping
@click.option('--note', help='''first
> second''')
$ app --help
  --note TEXT  first"""
        (spec,) = self.examples(text)
        self.assertEqual(spec["param"]["attrs"]["help"], "first\n> second")

    def test_help_cannot_be_taken_from_a_different_executable(self):
        text = """Unexpected help output
@click.command()
@click.option('--switch', is_flag=True)
def run(switch):
run()
$ python sample.py --help
Usage: sample.py [OPTIONS]"""
        self.examples(text)
        self.examples(text.replace("Usage: sample.py", "Usage: sample.py.other"), 0)
        self.examples(text.replace("Usage:", "$ python sample.py bad*\nUsage:"), 0)

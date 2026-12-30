"""Synthetic checks for source-backed Click declaration and parser fixtures."""

from __future__ import annotations

import copy
import json
import unittest

from stillbroken.lab import click_fixture, click_schema
from stillbroken.lab.click_contracts import infer

_TICK = chr(96)
_FENCE = 3 * _TICK


def quote(value):
    return _TICK + value + _TICK


def code(value):
    return _FENCE + "\n" + value.strip() + "\n" + _FENCE + "\n"


def request(title, source, terminal):
    return title + "\n\n" + code(source) + code(terminal)


class FixtureTests(unittest.TestCase):
    def proposals(self, text, count=1):
        rows = infer(text)
        self.assertEqual(len(rows), count, rows)
        for row in rows:
            self.assertTrue(row["summary"] and row["limit"])
            self.assertTrue(all(q and q in text for q in row["evidence"]))
            self.assertLessEqual(sum(map(len, row["evidence"])), 1536)
            spec = row["spec"]
            schema = click_fixture if spec["action"] == "contract" else click_schema
            schema.validate(json.loads(json.dumps(spec)))
            if schema is click_fixture:
                for forbidden in ("callback", "expression", "module", "path_value", "code"):
                    with self.assertRaises(ValueError):
                        click_fixture.validate({**spec, forbidden: "opaque"})
        return [row["spec"] for row in rows]

    def test_selection_is_checked_by_the_installed_decorator(self):
        text = request(
            "Wrong command name",
            """
import click as cl
@cl.group()
def user(): pass
@user.command()
def list_records(): ...
""",
            "$ python portal.py list-records\n$ python portal.py list_records",
        )
        bad, good = self.proposals(text, 2)
        self.assertEqual(bad["request"]["argv"], ["list_records"])
        self.assertEqual(good["symbol"], "list_records")
        self.assertFalse(good["bare"])
        self.proposals(text.replace("@user.command()", '@user.command("other")'), 0)
        for invalid in ("x.y", "_unsafe", "def", "__init__", "x" * 65, False, "x/y"):
            with self.assertRaises(ValueError):
                click_fixture.validate({**bad, "symbol": invalid})

    def test_bare_registration_requires_an_actual_help_request(self):
        report = (
            quote("@menu.command")
            + " without parentheses does not list subcommands. "
            + quote("view --help")
        )
        (spec,) = self.proposals(report)
        self.assertTrue(spec["bare"])
        self.assertIsNone(spec["symbol"])
        self.proposals(report.replace("--help", "--version"), 0)
        self.proposals(report.replace("@menu.command", "@menu.command()"), 0)

    def test_group_name_anchors_the_real_launch(self):
        text = request(
            "Environment lost during sibling invocation",
            """
@click.group()
def root(): pass
@root.command()
@click.option("--zone", envvar="DEMO_ZONE")
def one(zone): pass
@root.command()
@click.pass_context
def two(ctx): ctx.invoke(one)
""",
            "DEMO_ZONE=blue python try.py two",
        )
        (spec,) = self.proposals(text)
        self.assertEqual(spec["invoke"]["env"], {"DEMO_ZONE": "blue"})
        self.assertEqual(spec["command"]["commands"][1]["dispatch"]["target"], "one")
        self.proposals(text.replace("try.py two", "try.py three"), 0)
        self.proposals(text.replace("try.py two", "try.py two | head"), 0)
        self.proposals(text.replace("ctx.invoke(one)", "ctx.invoke(unknown)"), 0)

    def test_stated_environment_continues_only_in_its_shell_block(self):
        text = request(
            "Unexpected behavior with environment settings",
            """
@click.group()
@click.version_option(version="2.1")
def root(): pass
@root.command()
def run(): pass
root(auto_envvar_prefix="DEMO")
""",
            "$ export DEMO_VERSION=1\n$ python x.py\n$ python x.py run",
        )
        examples = self.proposals(text, 2)
        self.assertEqual([row["request"]["argv"] for row in examples], [[], ["run"]])
        self.assertTrue(all(row["request"]["invoke"]["env"] == {"DEMO_VERSION": "1"} for row in examples))
        self.proposals(text.replace('version="2.1"', ""), 0)
        self.proposals(text.replace("DEMO_VERSION", "UNKNOWN"), 0)
        self.proposals(text.replace("$ python x.py run", "$ unset DEMO_VERSION\n$ python x.py run"), 0)

    def test_native_tuple_shorthand_is_preserved_only_with_explicit_legacy_context(self):
        text = request(
            "TypeError with Python 2.7",
            """
@click.command()
@click.option("--item", type=(str, unicode, float))
def send(item): pass
send()
""",
            "$ python2.7 entry.py",
        )
        (spec,) = self.proposals(text)
        self.assertEqual(spec["operation"], "tuple")
        self.assertEqual(
            spec["request"]["command"]["params"][0]["attrs"]["type"]["types"], ["str", "str", "float"]
        )
        self.proposals(text.replace("Python 2.7", "Python 3.11").replace("python2.7", "python3"), 0)
        self.proposals(text.replace("unicode", "UserType"), 0)

    def test_print_syntax_never_requires_evaluating_the_callback(self):
        body = """
@click.command()
@click.argument("coords",nargs=2,default=(5,7))
def route(coords):
    print coords
route()
"""
        text = "Wrong tuple defaults\n" + code(body) + "I run it without arguments."
        (spec,) = self.proposals(text)
        self.assertEqual(spec["argv"], [])
        self.assertEqual(spec["command"]["params"][0]["attrs"]["default"], {"tuple": [5, 7]})
        self.proposals(text.replace("without arguments", "normally"), 0)
        self.proposals(text.replace("print coords", "print coords; custom()"), 0)

    def test_choice_iterator_is_data_only_and_prioritizes_the_diagnostic(self):
        source = """
LABELS = {"a": 40, "b": 5}
@click.command()
@click.option("-l", multiple=True, type=click.Choice(k[0] for k in sorted(LABELS.items(), key=lambda v:v[1])))
def main(l): pass
main()
"""
        text = request(
            "Generator consumed out of order",
            source,
            "$ python t.py -l b -l a\n$ python t.py -l a -l b\nError: Invalid value for '-l'",
        )
        bad, good = self.proposals(text, 2)
        self.assertEqual(bad["request"]["argv"][-1], "b")
        self.assertEqual(good["request"]["command"]["params"][0]["attrs"]["type"]["choices"], ["b", "a"])
        for bad_expression in ("call(v)", "v[0]", "name", "v.method()"):
            self.proposals(text.replace("v[1]", bad_expression), 0)
        self.proposals(text.replace("k[0] for k", "custom(k) for k"), 0)
        self.proposals(text.replace("@click.command()", "LABELS.clear()\n@click.command()"), 0)

    def test_literal_metavar_rejects_all_custom_logic(self):
        source = """
class Label(click.ParamType):
    def get_metavar(self, param):
        return "SAMPLE"
@click.command()
@click.help_option()
@click.argument("key",type=Label())
def read(key): pass
"""
        text = request("metavar ignored", source, "$ read --help")
        (spec,) = self.proposals(text)
        self.assertEqual(spec["label"], "SAMPLE")
        self.assertTrue(spec["help_option"])
        self.proposals(text.replace('return "SAMPLE"', "return get_label()"), 0)
        self.proposals(text.replace("def get_metavar", "def convert"), 0)
        self.proposals(text.replace("$ read --help", "$ read item"), 0)

    def test_bad_callback_keyword_uses_the_signature_not_argv(self):
        short = "@click.option('-f','--f','--filename')\ndef show(filename):"
        long = short.replace("'--f','--filename'", "'--filename','--f'")
        text = (
            "The first works.\n"
            + code(long)
            + code(short)
            + "TypeError: show() got an unexpected keyword argument 'f'"
        )
        issue, control = self.proposals(text, 2)
        self.assertEqual(issue["params"][0]["decls"][1], "--f")
        self.assertEqual(control["required"], ["filename"])
        self.proposals(text.replace("show() got", "dependency() got"), 0)
        self.proposals(text.replace("argument 'f'", "argument 'unrelated'"), 0)

    def test_missing_context_argument_is_distinct_from_parameter_naming(self):
        text = (
            code("""
@click.group()
@click.option("--format")
def export(ctx,format): custom()
""")
            + "TypeError: export() missing 1 required positional argument: 'ctx'"
        )
        (spec,) = self.proposals(text)
        self.assertEqual(spec["required"], ["ctx", "format"])
        self.proposals(text.replace("def export", "@click.pass_context\ndef export"), 0)

    def test_no_path_reaches_any_parser_or_converter(self):
        text = (
            code("""
@click.command()
@click.option("--out", type=click.Path(writable=True), default=click.Path("unreachable"))
def show(out): pass
""")
            + "File core.py, line 3, in get_default\nTypeError: missing required positional argument: 'value'"
        )
        (spec,) = self.proposals(text)
        self.assertEqual(spec, {"action": "contract", "operation": "callable_default", "decls": ["--out"]})
        for key in ("value", "type", "filename", "input", "argv", "default", "path"):
            with self.assertRaises(ValueError):
                click_fixture.validate({**spec, key: "/not-a-real-input"})
        self.proposals(text.replace('click.Path("unreachable")', "custom()"), 0)
        self.proposals(text.replace("in get_default", "in convert"), 0)

    def test_declaration_never_parses_a_sample_path(self):
        text = (
            code("""
@click.argument("series", "piece", type=click.Path(), nargs=-1)
def show(series):
""")
            + "The help text uses the wrong parameter name."
        )
        (spec,) = self.proposals(text)
        self.assertTrue(spec["path"])
        for attrs in ({"type": "Path"}, {"callback": "anything"}, {"default": "test"}, {"prompt": True}):
            with self.assertRaises(ValueError):
                click_fixture.validate({**spec, "param": {**spec["param"], "attrs": attrs}})
        self.proposals(text.replace('series", "piece', "series"), 0)

    def test_invalid_declarations_need_real_data_and_a_failure(self):
        for line in (
            '@click.option("--batch", 33)',
            '@click.argument("foo",help="note")',
            '@click.option("-p",nargs=-1)',
            '@click.version_option(version="rc1",param_decls="-x")',
        ):
            text = "TypeError during construction\n" + code(line + "\ndef fn(x): pass")
            self.proposals(text)
            self.proposals(text.replace("TypeError during construction", "Consider this proposal"), 0)
        self.proposals("TypeError\n" + code("@click.option(...,nargs=-1,...)\ndef fn(x): pass"), 0)

    def test_hidden_prompt_only_tests_an_explicit_blank_input(self):
        text = "Keeps asking if I enter an empty line.\n" + code("""
@click.command()
@click.option("--code", prompt=True, hide_input=True)
def menu(code): pass
""")
        (spec,) = self.proposals(text)
        self.assertEqual(spec["operation"], "hidden_empty")
        self.proposals(text.replace("empty line", "short word"), 0)
        self.proposals(text.replace("prompt=True", "prompt=True, confirmation_prompt=True"), 0)
        with self.assertRaises(ValueError):
            click_fixture.validate({**spec, "input": "other"})

    def test_numeric_datetime_allowlist(self):
        report = request(
            "DateTime output includes the unexpected time",
            """
import click
@click.command()
@click.option("--day", type=click.DateTime(formats=["%Y%m%d"]))
def select(day):
    print(day)
""",
            "$ python3 show.py --day 20250125",
        )
        (spec,) = self.proposals(report)
        self.assertEqual(spec["formats"], ["%Y%m%d"])
        self.proposals(report.replace("%Y%m%d", "%x-%Z"), 0)
        self.proposals(report.replace("%Y%m%d", ".*"), 0)

    def test_sibling_call_never_recurses_or_read_process_arguments(self):
        text = request(
            "Unexpected extra arguments",
            """
@click.group()
def app(): pass
@app.command("choose")
def start():
    finish()
@app.command("done")
def finish(): pass
app()
""",
            "$ python cmd.py choose",
        )
        (spec,) = self.proposals(text)
        self.assertEqual(spec["target"], "done")
        self.proposals(text.replace("    finish()", "    other()"), 0)
        for target in ("choose", "missing", None):
            with self.assertRaises(ValueError):
                click_fixture.validate({**spec, "target": target})

    def test_legacy_observer_needs_a_warning(self):
        report = request(
            "Repeated diagnostic",
            """
def verify(ctx, x): custom()
@click.command()
@click.option("--x",callback=verify)
def cli(x): pass
cli()
""",
            "$ python t.py\nWarning: Invoked legacy parameter callback",
        )
        (spec,) = self.proposals(report)
        self.assertEqual(spec["operation"], "legacy_callback")
        self.proposals(report.replace("Invoked legacy parameter callback", "Different warning"), 0)
        self.proposals(report.replace("verify(ctx, x)", "verify(ctx, param, x)"), 0)

    def test_variadic_argument_data_isolated_from_filesystem(self):
        text = request(
            "Double-dash argument separator disappears",
            """
@click.command()
@click.argument("names",nargs=-1,type=click.Path(exists=True))
def show(names): custom()
show()
""",
            "$ python show.py alpha -- beta",
        )
        (spec,) = self.proposals(text)
        self.assertEqual(spec["action"], "parse")
        self.assertNotIn("Path", json.dumps(spec))
        self.proposals(text.replace("alpha -- beta", "alpha beta"), 0)
        self.proposals(text.replace("type=click.Path(exists=True)", "type=custom()"), 0)

    def test_no_required_value_means_no_path_conversion(self):
        report = request(
            "Missing argument on empty launch",
            """
@click.command()
@click.argument("target",type=click.Path(exists=True))
def move(target): custom()
move()
""",
            "$ python run.py\nUsage: run.py [OPTIONS] TARGET\nError: Missing argument 'TARGET'.",
        )
        (spec,) = self.proposals(report)
        self.assertNotIn("Path", json.dumps(spec))
        self.proposals(report.replace("'TARGET'", "'OTHER'"), 0)
        self.proposals(report.replace("$ python run.py", "$ python run.py real"), 0)

    def test_help_positions_require_independent_usage_and_two_launches(self):
        report = "Unexpected help order\n" + code("""
$ tool --help view
Usage: tool [OPTIONS] COMMAND [ARGS]...
Commands:
  view
$ tool view --help
Usage: tool view [OPTIONS]
""")
        first, second = self.proposals(report, 2)
        self.assertEqual(first["argv"], ["--help", "view"])
        self.assertEqual(second["argv"], ["view", "--help"])
        self.proposals(report.replace("$ tool view --help", "nothing"), 0)
        self.proposals(report.replace("  view", "  other"), 0)

    def test_root_leftovers_are_requested_explicitly(self):
        text = "Missing leftover arguments in root ctx.args. " + quote("store show --id 2")
        (spec,) = self.proposals(text)
        self.assertEqual(spec["request"]["argv"], ["show", "--id", "2"])
        self.proposals(text.replace("ctx.args", "ctx.params"), 0)
        altered = copy.deepcopy(spec)
        altered["request"]["command"]["commands"][0]["params"][0]["attrs"]["type"] = "Path"
        with self.assertRaises(ValueError):
            click_fixture.validate(altered)

    def test_mixed_help_aliases_do_not_depend_on_short_alias_tie_breaking(self):
        report = request(
            "Wrong help option order",
            """
class Entries(click.MultiCommand):
    def list_commands(self, ctx): return registry()
    def get_command(self, ctx, name): return unresolved()
SETTINGS = dict(help_option_names=["--help","-?","-h"],token_normalize_func=lambda word:word.lower())
cmd = Entries(help="Overview", context_settings=SETTINGS)
""",
            """
Usage: example [OPTIONS] COMMAND [ARGS]...
Options:
  -h, -?, --help  Show this message and exit.
Commands:
  start
""",
        )
        (spec,) = self.proposals(report)
        self.assertEqual(spec["operation"], "help_layout")
        self.assertEqual(
            spec["command"]["attrs"]["context_settings"], {"help_option_names": ["--help", "-?", "-h"]}
        )
        self.assertNotIn("registry", json.dumps(spec))
        self.proposals(report.replace("word.lower()", "custom(word)"), 0)
        self.proposals(report.replace("get_command", "format_help"), 0)
        self.proposals(report.replace("-?", "-!"), 0)
        rejected = {"kind": "option", "decls": ["-?"], "attrs": {}}
        with self.assertRaises(ValueError):
            click_schema.validate({"action": "parameter", "operation": "name", "param": rejected})

    def test_special_conditions_are_never_executed(self):
        group = request(
            "Nested help before dispatch",
            """
@click.group()
@click.pass_context
def cli(ctx):
    ctx.obj = "harmless"
@cli.command()
def launch(): pass
cli()
""",
            "$ python app.py run\nError: No such command 'run'.",
        )
        (spec,) = self.proposals(group)
        self.assertEqual(spec["argv"], ["run"])
        self.assertNotIn("harmless", json.dumps(spec))
        self.proposals(group.replace('ctx.obj = "harmless"', "ctx.obj = custom()"), 0)
        self.proposals(group.replace("app.py run", "app.py other"), 0)
        self.proposals(group.replace("app.py run", "app.py run && other"), 0)

    def test_group_and_child_help_without_argv_invention(self):
        report = "Mandatory parent argument missing\n> tool folder FOLDER_KEY sub\nRun tool folder 72 read --help."
        (spec,) = self.proposals(report)
        self.assertEqual(spec["argv"], ["folder", "72", "read", "--help"])
        self.assertEqual(spec["command"]["commands"][0]["params"][0]["decls"], ["FOLDER_KEY"])
        self.proposals(report.replace("folder 72", "other 72"), 0)
        self.proposals(report.replace("folder 72", "folder FOLDER_KEY"), 0)

    def test_group_result_callback_is_bound_only_from_explicit_details(self):
        report = (
            "The result handler is not called without a subcommand. "
            + quote("@group.resultcallback()")
            + " "
            + quote("invoke_without_command=True")
        )
        (spec,) = self.proposals(report)
        self.assertFalse(spec["bare"])
        self.assertTrue(spec["legacy"])
        self.proposals(report.replace("True", "False"), 0)
        self.proposals(report.replace("not called", "called"), 0)

    def test_help_default_is_grounded_by_one_declaration(self):
        text = "Empty default is not displayed\n" + code("""
@menu.command()
@click.option("--label",default="",show_default=True)
def show(label): pass
""")
        (spec,) = self.proposals(text)
        self.assertEqual(spec["action"], "help")
        self.assertEqual(spec["command"]["params"][0]["attrs"]["default"], "")
        self.proposals(text.replace("True", "False"), 0)
        self.proposals(text.replace('default=""', "default=fetch()"), 0)

    def test_explicit_omission_is_not_filled_from_error_output(self):
        text = "Unexpected default if --tag is not supplied\n" + code("""
@click.command()
@click.option("--tag", default="test")
def show(tag): pass
""")
        (spec,) = self.proposals(text)
        self.assertEqual(spec["argv"], [])
        self.proposals(text.replace("--tag is", "--other is"), 0)
        self.proposals(text.replace('default="test"', 'default="test",envvar="TAGS"'), 0)

    def test_annotated_launch_is_bound_within_the_local_comment_scope(self):
        text = "Invalid help option\n" + code("""
@click.command()
@click.argument("help")
def one(help): pass
# > python -m tool ok
# success
# > python -m tool --help
# Error: Missing argument 'HELP'.

@click.command()
@click.argument("other")
def two(other): pass
# > python -m tool ok
# success
""")
        (spec,) = self.proposals(text)
        self.assertEqual(spec["command"]["name"], "one")
        self.assertEqual(spec["argv"], ["--help"])
        self.proposals(text.replace("# Error:", "# Desired:"), 0)

    def test_direct_commented_group_exception_is_observed_before_handler(self):
        text = "No usage error returned\n" + code("""
@click.group()
def cli(): pass
@cli.command()
def list_files(): pass
if __name__ == "__main__":
    try:
        cli(standalone_mode=False)
    except click.UsageError as exc:
        print(exc)
        # $ ./app unavailable
        # $ ./app
""")
        empty, unknown = self.proposals(text, 2)
        self.assertEqual(empty["argv"], [])
        self.assertEqual(unknown["argv"], ["unavailable"])
        self.assertFalse(unknown["invoke"]["standalone_mode"])
        self.proposals(text.replace("False", "True"), 0)

    def test_slash_prefix_behavior_needs_a_corroborating_control(self):
        text = "Silent failure on unknown command\n" + code("""
$ track typo
Usage: track [OPTIONS] COMMAND [ARGS]...
Error: No such command 'typo'.
$ track /typo
Usage: track [OPTIONS] COMMAND [ARGS]...
Commands:
  show
""")
        issue, control = self.proposals(text, 2)
        self.assertEqual(issue["argv"], ["/typo"])
        self.assertEqual(control["argv"], ["typo"])
        self.proposals(text.replace("$ track typo", "$ track other"), 0)
        self.proposals(text.replace("$ track /typo", "$ track /dir/typo"), 0)

    def test_environment_level_uses_no_host_values(self):
        text = request(
            "Environment unexpectedly overrides flag",
            """
import logging
@click.command()
@click.option("--trace", is_flag=True, flag_value=logging.INFO, envvar="DETAIL")
def trace(trace): assert trace == logging.INFO
trace()
""",
            "$ DETAIL=1 python app.py",
        )
        (spec,) = self.proposals(text)
        self.assertEqual(spec["command"]["params"][0]["attrs"]["flag_value"], 20)
        self.assertEqual(spec["invoke"]["env"], {"DETAIL": "1"})
        self.proposals(text.replace("logging.INFO", "logging.OTHER"), 0)
        self.proposals(text.replace("DETAIL=1", "OTHER=1"), 0)

    def test_malformed_reports_and_host_only_symptoms_are_ignored(self):
        text = request(
            "Shell completion callback on windows",
            """
@click.command()
@click.option("--day",type=click.DateTime())
def main(day): pass
main()
""",
            "$ python sample.py --day 2025-01-23",
        )
        for invalid in (
            None,
            True,
            [],
            {},
            "x" * 32001,
            "\0",
            text,
            text.replace(
                "Shell completion callback on windows", "Feature request: add support for sample dates"
            ),
        ):
            self.proposals(invalid, 0)
        for invalid in (
            None,
            [],
            {"action": "contract"},
            {"action": "contract", "operation": "unknown"},
            {"action": "contract", "operation": "iterator", "request": {}},
        ):
            with self.assertRaises(ValueError):
                click_fixture.validate(invalid)

    def test_reassigned_module_or_keyword_cannot_turn_into_a_real_click_example(self):
        text = request(
            "DateTime rendering is wrong",
            """
import click
@click.command()
@click.option("--year",type=click.DateTime())
def show(year): pass
show()
""",
            "$ python run.py --year 2026-02-01",
        )
        self.proposals(text)
        for replacement in (
            "import other as click",
            "click = custom()",
            "click.DateTime = custom()",
            "from other import click",
        ):
            self.proposals(text.replace("import click", replacement), 0)
        report = (
            "The result handler is not called without a subcommand. "
            + quote("@group.resultcallback(custom)")
            + " "
            + quote("invoke_without_command=True")
        )
        self.proposals(report, 0)

"""Regression tests for example recovery, citation scope and numeric selection."""

import collections
import copy
import json
import subprocess
import time
from unittest import TestCase
from unittest.mock import patch

from workbench import (
    bindings,
    contract,
    grounded,
    evidence_planner as planner,
    index,
    model,
    observations,
    reading_worker as worker,
    report_inputs,
    service,
)
from workbench.report_blocks import Document
from stillbroken.intake import report_text

SOURCE = b"""def label(value, **options):
    return str(value)
def render(value):
    return str(value)
def load(value):
    return value
class Code:
    def __init__(self, *values):
        pass
    def __getitem__(self, i):
        pass
"""
MULTIPLE = """```pycon
>>> from toy import label
>>> label('home')
3
>>> label('guest')
5
```

The home label should be returning 5 as in the other examples above."""


def ok(value):
    return {"status": "ok", "value": value}


def scan():
    counts = collections.Counter()
    return index._snapshot(
        "toy", index._plan("toy", {"toy.py": len(SOURCE)}, counts), {"toy.py": SOURCE}, counts
    )


class Reader:
    name = "test device"

    def __init__(self, reply):
        self.reply = reply
        self.log = []

    def complete(self, messages, **options):
        self.log.append((messages, options))
        return model.Completion(self.reply, 71, 2, 7)


class SelectEvidence(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.snapshot = scan()
        cls.catalog = contract.Catalog(cls.snapshot)
        cls.report = {"title": "First label has wrong width", "body": MULTIPLE}
        cls.prior = grounded.investigate(cls.snapshot, cls.report)
        cls.text = report_text(cls.report)

    def draft(self, body):
        return planner.investigate(self.snapshot, {"body": body})["plan"] or {}

    def test_real_compiler_indexes_the_complete_inline_expression(self):
        body = "For example, Code(7, 31, 0)[2] returns None when it should return 0."
        plan = self.draft(body)
        self.assertEqual(plan["call"], "toy.Code(7, 31, 0)[2]")
        self.assertEqual(plan["expected"], ok(0))
        self.assertEqual(plan["basis"], body)
        self.assertEqual(plan["line"], plan["result_source"]["line"])
        self.assertEqual(observations.parse_call(plan["call"], self.catalog), plan["spec"])
        self.assertIn("[2]", service.draft(self.catalog, plan["spec"], plan["expected"])["test"]["source"])

    def test_closed_constructors_keep_type_and_order(self):
        plan = self.draft("""```py
import toy
toy.label(dict(b=False, a=0))
```
The correct output should be
`'b then a'`""")
        self.assertEqual(plan["call"], "toy.label({'b': False, 'a': 0})")
        self.assertEqual(plan["expected"], ok("b then a"))
        self.assertEqual(plan["basis"], "`'b then a'`")

    def test_unfenced_highlights_need_a_parallel_observation(self):
        body = """### Expected behavior
>>> label(2)
'deux **jours**'

### Actual behavior
>>> label(2)
'deux **jour**'"""
        plan = self.draft(body)
        self.assertEqual(plan["expected"], ok("deux jours"))
        self.assertEqual(plan["basis"], "'deux **jours**'")
        self.assertEqual(plan["result_source"]["method"], "highlight")
        for text in (
            body.split("### Actual")[0],
            body.replace("**jour**", "jour"),
            body.replace("label(", "render("),
        ):
            with self.subTest(body=text):
                self.assertNotEqual(self.draft(text).get("expected"), ok("deux jours"))
        fenced = "### Expected behavior\n```pycon\n>>> label(2)\n'deux **jours**'\n```"
        self.assertEqual(self.draft(fenced)["expected"], ok("deux **jours**"))

    def test_preserve_real_line_breaks_inside_repr_loop_values(self):
        text = r"""```py
for char in ['\u2028', '\x0b']:
    print(ascii(toy.label(char)))
```
### Expected
```
'one\u2028two\n'
'one\x0btwo\n'
```"""
        plan = self.draft(text)
        self.assertEqual(plan["expected"], ok("one\u2028two\n"))
        self.assertEqual(plan["basis"], r"'one\u2028two\n'")
        self.assertEqual(plan["result_source"]["method"], "position")
        for change in (
            text.replace(r"'one\x0btwo\n'", ""),
            text.replace(r"\x0b", r"\u2028"),
            text.replace("### Expected", "### Observed"),
        ):
            with self.subTest(body=change):
                self.assertIsNone(self.draft(change).get("expected"))

    def test_typed_pair_requires_the_same_argument(self):
        text = '### Expected\n3 formatted as "three"\n\n### Actual\n3 formatted as "tres"\n\nSteps\n* `label(3)`'
        plan = self.draft(text)
        self.assertEqual(plan["expected"], ok("three"))
        self.assertEqual(plan["result_source"]["method"], "paired")
        self.assertEqual(plan["basis"], '3 formatted as "three"')
        self.assertIsNone(self.draft(text.replace("label(3)", "label('3')")).get("expected"))

    def test_only_explicitly_printed_lines_may_ignore_final_newline(self):
        body = """```python
print(toy.render("page"))
```
should print
~~~
``quoted``
  next
~~~"""
        plan = self.draft(body)
        self.assertEqual(plan["expected"], ok(["``quoted``", "  next"]))
        self.assertEqual(plan["call"], "str(toy.render('page')).splitlines()")
        changed = self.draft("The final newline is missing.\n" + body)
        self.assertNotEqual(changed.get("expected"), plan["expected"])

    def test_later_observation_never_supplies_an_intermediate_result(self):
        for suffix, result in [("len(s)", "4"), ("s == 'abc'", "True"), ("s[0]", "'a'")]:
            body = f"s = toy.label(7)\nprint({suffix})\n\nExpected output: {result}"
            plan = self.draft(body)
            with self.subTest(body=body):
                if plan.get("call") == "toy.label(7)":
                    self.assertIsNone(plan["expected"])
                    self.assertNotIn("result_source", plan)
                    self.assertFalse(plan["basis"])

    def test_unresolved_conflicts_and_qualified_answers_stay_open(self):
        for question in (
            "Expected: 7\nAlternatively: 8",
            "Expected: 7\nor 9",
            "Expected\n```\n7\n```\n```\n8\n```",
            "Expected exception: 'unknown code'",
            "Should raise:\n'unknown code'",
            "I had expected a `TypeError` here. The same call with `allow_float=True` is the one that should return 125.",
            "I might be wrong, it should return 9.",
            "The other function should return 7.",
            "If called with a different flag, it should return 2.",
            "The old test is obsolete. Should return 1 or 9.",
            "Expected: 0\nExpected: False",
            "The title should be 'blank'.",
        ):
            with self.subTest(question=question):
                plan = self.draft("toy.label(7)\n" + question)
                self.assertIsNone(plan.get("expected"))
        self.assertEqual(
            self.draft("toy.label(7)\nExpected exception: ValueError")["expected"],
            dict(status="exception", exception="ValueError"),
        )

    def test_transcript_with_internal_blank_does_not_end_prematurely(self):
        example = "Expected\n```pycon\n>>> print(toy.label(7))\nfirst\n\nsecond\n```"
        plan = self.draft(example)
        self.assertIn(plan.get("expected"), [None, ok(["first", "", "second"])])

    def test_incomplete_expressions_do_not_become_whole_calls(self):
        for body in (
            "The expression `toy.label('a')+3` should return 4.",
            "Adding two in `2 + toy.label('a')` should return 3.",
            "```python\ntoy.label('x') == 'x'\n```\nExpected output:\nTrue",
            "```py\na=toy.label(dict(x=4))\nprint(23)\n```\nExpected output:\n```\n23\n```",
            "```py\na=toy.label(dict(x=4))\nprint('Total',a)\n```\nExpected:\n'Total 4'",
            "```py\ntoy.label(dict(x=4))\n```\nThat works. This fails:\n```py\ntoy.label(unknown)\n```\nExpected output:\n'one'",
        ):
            with self.subTest(body=body):
                self.assertIsNone(self.draft(body).get("expected"))

    def test_visible_claim_must_belong_to_the_primary_report(self):
        for body in (
            "I don't think it should return 'one'.",
            "We never agreed it must return 'one'.",
            "I disagree that the expected result is:\n'one'",
            "Expected:\n'one'\n'uno'",
            "<!--\nExpected:\n'one'\n-->",
            "<!-- Old template\nIt should return 'one'.\n-->",
        ):
            with self.subTest(body=body):
                self.assertIsNone(self.draft("toy.label(dict(k=1))\n" + body).get("expected"))
        report = {
            "title": "Counter off by one",
            "body": "toy.label('x') gives zero.",
            "linked": [
                {
                    "url": "https://github.com/test/kit/issues/45",
                    "title": "Legacy labels",
                    "body": "Expected: 'label'",
                }
            ],
        }
        self.assertIsNone((planner.investigate(self.snapshot, report)["plan"] or {}).get("expected"))
        primary = "<!-- Heading\nExpected: 'bad'\n-->\ntoy.label(dict(k=3))\nExpected output: 'new'"
        good = self.draft(primary)
        self.assertEqual(good["expected"], ok("new"))
        self.assertEqual(good["line"], 4)
        self.assertEqual(planner._visible("```\n<!-- data -->\n```"), "```\n<!-- data -->\n```")

    def test_printer_outputs_are_not_python_types(self):
        for token in ("ValueError", "True", "0", "None"):
            with self.subTest(token=token):
                body = (
                    f"```py\nprint(toy.label(dict(key=42)))\n```\nExpected output:\n```text\n{token}\n```"
                )
                plan = self.draft(body)
                self.assertEqual(plan["call"], "str(toy.label({'key': 42})).splitlines()")
                self.assertEqual(plan["expected"], ok([token]))

    def test_printed_scalars_in_prose_are_not_exception_or_return_types(self):
        for message, printed in [
            ("Expected output:\nValueError", "ValueError"),
            ("Expected output:\nTrue", "True"),
            ("It should print 23.", "23"),
        ]:
            with self.subTest(message=message):
                plan = self.draft("```python\nprint(toy.label(dict(k=1)))\n```\n" + message)
                self.assertEqual(plan["call"], "str(toy.label({'k': 1})).splitlines()")
                self.assertEqual(plan["expected"], ok([printed]))

    def test_unfenced_disconnected_lines_do_not_become_one_answer(self):
        plan = self.draft("Expected:\n>>> toy.label(dict(k=1))\n'one'\n\n'another line'")
        self.assertIsNone(plan.get("expected"))

    def test_positional_answers_require_one_direct_print_per_iteration(self):
        for code in (
            "    repr(toy.label(n))\n    print(n)",
            "    value = repr(toy.label(n))\n    print(n)",
            "    print(n)\n    print(repr(toy.label(n)))",
        ):
            body = "```py\nfor n in [1,2]:\n" + code + "\n```\nExpected\n```\n1\n2\n```"
            with self.subTest(code=code):
                self.assertIsNone(self.draft(body).get("expected"))

    def test_operation_identity_uses_type_and_order(self):
        for left, right in [
            ({"k": 1}, {"k": True}),
            ({"k": 1}, {"k": 1.0}),
            ({"b": 0, "a": 1}, {"a": 1, "b": 0}),
        ]:
            with self.subTest(left=left, right=right):

                def choice(fields):
                    return dict(spec=observations.parse_call(f"toy.label({fields!r})", self.catalog))

                self.assertFalse(planner._same_operation(choice(left), choice(right)))

                def keyword(fields):
                    return ", ".join(f"{k}={v!r}" for k, v in fields.items())

                body = (
                    f"`toy.label(dict({keyword(left)}))` works. "
                    f"Only `toy.label(dict({keyword(right)}))` should return 'yes'."
                )
                proposal = self.draft(body)
                if proposal.get("expected"):
                    self.assertTrue(planner._same_operation(proposal, choice(right)))

    def test_selection_is_a_numeric_decision_and_shares_the_tool_budget(self):
        prior = copy.deepcopy(self.prior)
        prior["usage"]["calls"] = 3
        before = copy.deepcopy(prior)
        reader = Reader("1")
        with patch.object(observations, "run", side_effect=AssertionError("No execution during planning")):
            value = planner.refine(prior, self.snapshot, self.text, model=reader)
        self.assertEqual(len(reader.log), 1)
        self.assertEqual(value["plan"]["call"], "toy.label('home')")
        self.assertEqual(value["plan"]["expected"], ok(5))
        self.assertEqual(prior, before)
        self.assertEqual(value["usage"]["calls"], 4)
        self.assertEqual(value["usage"]["output_tokens"], 2)
        messages, options = reader.log[0]
        self.assertLessEqual(options["tokens"], 384)
        payload = json.loads(messages[1]["content"])
        self.assertEqual(set(payload), {"report", "candidates"})
        self.assertEqual(payload["report"], self.text)
        self.assertEqual(len(payload["candidates"]), 2)
        self.assertEqual(value["plan"]["basis"], MULTIPLE.split("\n")[-1])
        self.assertEqual(value["version"], "repo-v6")

    def test_selection_cannot_invent_answers_or_use_extra_turns(self):
        for answer in ("0", "01", "1; 9", "1.0", "-1", "3", '{"answer":123}', "True"):
            with self.subTest(answer=answer):
                reader = Reader(answer)
                result = planner.refine(self.prior, self.snapshot, self.text, model=reader)
                self.assertIsNone((result["plan"] or {}).get("expected"))
                self.assertEqual(len(reader.log), 1)
        for changes, deadline in [
            ({"calls": 4}, None),
            ({"errors": 1}, None),
            ({}, time.monotonic() - 2),
        ]:
            copy_ = copy.deepcopy(self.prior)
            copy_["usage"].update(changes)
            reader = Reader("1")
            planner.refine(copy_, self.snapshot, self.text, model=reader, deadline=deadline)
            self.assertEqual(reader.log, [])
        with self.assertRaises(model.Cancelled):
            planner.refine(self.prior, self.snapshot, self.text, cancel=lambda: True)

    def test_reader_process_is_bounded_and_has_no_checkout_or_history(self):
        source = bindings.Report("example", "example", False)
        with patch.object(subprocess, "run", side_effect=subprocess.TimeoutExpired("worker", 3)) as process:
            self.assertIsNone(planner._reader("example", source, []))
        self.assertIn("-IBS", process.call_args.args[0])
        self.assertEqual(process.call_args.kwargs["timeout"], 3)
        self.assertNotIn("HOME", process.call_args.kwargs["env"])
        self.assertEqual(json.loads(process.call_args.kwargs["input"]), ["example", "example", False, []])
        self.assertIsNone(worker.resolve("a\nb", "a", False, []))

    def test_invalid_worker_output_cannot_add_an_unchecked_wrapper(self):
        text = "toy.label(9)\nExpected: 4"
        packet = worker.resolve(text, text, False, [])["proposals"][0]
        self.assertEqual(planner._compile(packet, text.split("\n"), self.catalog)["expected"], ok(4))
        for change in ({"line": True}, {"end": 23}, {"call": "unknown.io(1)"}, {"select": "yes"}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                planner._compile(dict(packet, **change), text.split("\n"), self.catalog)
        for change in (
            {"method": "other"},
            {"observe": "lines"},
            {"kwargs": {"data": 5}},
            {"label": 3},
            {"expected": {"status": "ok", "value": {"$kind": "other"}}},
        ):
            with self.subTest(change=change), self.assertRaises((ValueError, KeyError)):
                planner._compile(
                    dict(packet, answer=dict(packet["answer"], **change)), text.split("\n"), self.catalog
                )


class ReadExamples(TestCase):
    def test_constructor_rewriting_requires_closed_arguments_and_no_shadowing(self):
        for code in (
            "dict=some_function\ntoy.label(dict(a=2))",
            "from elsewhere import dict\ntoy.label(dict(a=2))",
            "toy.label(dict(**values))",
            "toy.label(dict(a=2,a=9))",
            "toy.label(unknown)",
        ):
            with self.subTest(code=code):
                block = "```python\n" + code + "\n```"
                found, _ = report_inputs.collect(block, Document(block))
                self.assertFalse(found)
        text = "toy.label(list((1,2)))"
        found, _ = report_inputs.collect(text, Document(text))
        self.assertEqual(found[0].call, "toy.label([1, 2])")

    def test_masked_outputs_and_blocked_state_cannot_become_new_inputs(self):
        text = ">>> print('readout')\ntoy.label(2)\n\nExpected: 3"
        packet = worker.resolve(text, bindings.blank(text, bindings.outputs(text)), False, [])
        self.assertNotIn("toy.label", [r["call"].split("(")[0] for r in packet["proposals"]])
        self.assertEqual(worker.resolve("toy.label(2)", "toy.label(2)", True, [])["proposals"], [])

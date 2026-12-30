"""A report and model output are untrusted data. Planning never imports a project."""

import json
from pathlib import Path
import tempfile
from unittest import TestCase
from unittest.mock import patch

from workbench import agent, contract, evidence, examples, index, model, tools


class Model:
    name = "local-fixture"

    def __init__(self, *answers):
        self.answers = list(answers)
        self.inputs = []

    def complete(self, messages, *, tokens, cancel, timeout):
        self.inputs.append(messages.copy())
        reply = self.answers.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return model.Completion(json.dumps(reply) if isinstance(reply, dict) else reply, 123, 7, 5)


class AgentTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = index.scan(examples.FIXTURES / "before")
        cls.catalog = contract.Catalog(cls.base)

    def submit(self, body, **data):
        library = tools.Library(self.base, body)
        finished, _ = library.step(json.dumps({"tool": "probe", **data}))
        return library, finished

    def plan(self, body, **kw):
        return agent.investigate(self.base, {"body": body}, **kw)

    def test_literal_bypasses_model_on_single_assertion(self):
        with patch("workbench.isolate.run", side_effect=AssertionError):
            record = agent.investigate(self.base, examples.REPORTS[0], model=Model())
        self.assertEqual(record["usage"]["calls"], 0)
        self.assertEqual(record["plan"]["line"], 8)
        self.assertEqual(record["plan"]["spec"]["args"], ["23:45", "00:15"])
        self.assertEqual(record["plan"]["expected"], {"status": "ok", "value": 30})
        self.assertEqual(record["plan"]["symbol"]["name"], "shiftlog.clock.elapsed_minutes")
        self.assertTrue(record["tests"])

    def test_public_alias_and_literal_binding(self):
        p = self.plan(
            ">>> from shiftlog import elapsed_minutes as elapsed\n>>> start = '22:30'\n>>> assert elapsed(start, end='01:25') == 175"
        )["plan"]
        self.assertEqual(p["call"], "shiftlog.elapsed_minutes('22:30', end='01:25')")
        self.assertEqual(p["expected"]["value"], 175)

    def test_constructor_and_method_observation(self):
        p = self.plan(
            "from shiftlog import Shift\ns = Shift('22:30', '01:55')\nassert s.billable(break_minutes=15)==190"
        )["plan"]
        self.assertEqual(p["spec"]["method_kwargs"], {"break_minutes": 15})
        self.assertEqual(p["symbol"]["name"], "shiftlog.clock.Shift.billable")
        self.assertEqual(p["expected"]["value"], 190)

    def test_shadowed_names_never_resolve_to_unrelated_functions(self):
        examples = [
            "def format_duration(arg): return 'X'\nassert format_duration(75)=='X'",
            "format_duration=lambda arg:'X'\nassert format_duration(75)=='X'",
            "def test_one(format_duration):\n    assert format_duration(75)=='X'",
            "class format_duration: pass\nassert format_duration(75)=='X'",
            "import other as shiftlog\nassert shiftlog.format_duration(1)=='X'",
        ]
        for body in examples:
            with self.subTest(body=body):
                self.assertIsNone(self.plan(body)["plan"])
        self.assertTrue(
            self.plan("format_duration = 2\nfrom shiftlog import format_duration\nformat_duration(75)")[
                "plan"
            ]
        )

    def test_untrusted_statements_and_incomplete_calls(self):
        for call in (
            "foo(4)",
            "eval('1')",
            "str(__import__('pathlib'))",
            "shiftlog._internal(65)",
            "format_duration(3); format_duration(4)",
            "format_duration([x for x in range(3)])",
            "format_duration(75, bad=1)",
            "format_duration()",
            "format_duration(int('1'))",
            "Shift('22:30','01:20').billable(3)",
            "Shift('22:30','01:20').missing()",
            "Shift('22:30','01:20').__dict__",
            "format_duration(3).__class__",
            "format_duration(float('inf'))",
        ):
            with self.subTest(call=call), self.assertRaises(ValueError):
                evidence.parse_call(call, self.catalog)

    def test_unknown_or_competing_definitions_are_not_guessed(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name in ("first", "second"):
                (Path(tmp) / (name + ".py")).write_text("def greet(arg): return arg\n")
            cat = contract.Catalog(index.scan(Path(tmp)))
        with self.assertRaises(ValueError):
            cat.from_call({"target": "greet", "args": [7], "kwargs": {}})
        self.assertEqual(evidence.parse_call("second.greet(3)", cat)["module"], "second")

    def test_disagreement_about_an_expected_outcome(self):
        result = self.plan("format_duration(15) returns words. I expected 12 or 13.")
        self.assertIsNone(result["plan"])
        self.assertEqual(evidence.prose_expected("I get 3, but expected 4 instead of 3.")[0]["value"], 4)
        for sentence in (
            "I expected 12 or 13.",
            "Not expected 6",
            "I expected 7.2.1.",
            "should not be 0",
            "expected True and False",
        ):
            with self.subTest(sentence=sentence):
                self.assertIsNone(evidence.prose_expected(sentence)[0])

    def test_invalid_or_unsupported_result_is_removed(self):
        lib, finished = self.submit(
            "format_duration(15) gives 4. I expect 5.", call="format_duration(15)", want=4
        )
        self.assertTrue(finished)
        self.assertEqual(lib.dropped_expectations, 1)
        self.assertEqual(lib.plan["expected"]["value"], 5)
        lib, finished = self.submit("I passed 7 to format_duration.", call="format_duration(7)", want=4)
        self.assertTrue(finished)
        self.assertIsNone(lib.plan["expected"])

    def test_only_report_inputs_are_allowed(self):
        for text in [
            "I expected 42.",
            "It returned 42.",
            "There are no examples here.",
            "It got -42 instead of 12.",
        ]:
            with self.subTest(text=text):
                lib, finished = self.submit(text, call="format_duration(42)")
                self.assertFalse(finished)
                self.assertIsNone(lib.plan)

    def test_no_permutation_of_supplied_arguments(self):
        m = Model(
            {"tool": "probe", "call": "elapsed_minutes('01:25','22:30')"}, {"tool": "choose", "id": 1}
        )
        result = self.plan("elapsed_minutes('22:30', '01:25')", model=m)
        self.assertEqual(result["usage"]["rejections"], 1)
        self.assertEqual(result["plan"]["spec"]["args"], ["22:30", "01:25"])

    def test_selection_from_two_candidates(self):
        body = "`format_duration(75)` is fine, but `format_duration(0)` fails."
        result = self.plan(body)
        self.assertIsNone(result["plan"])
        self.assertEqual(len(result["alternatives"]), 2)
        chosen = self.plan(body, model=Model({"tool": "choose", "id": 2}))
        self.assertEqual(chosen["plan"]["spec"]["args"], [0])
        self.assertEqual(len(chosen["alternatives"]), 1)

    def test_model_search_read_and_correct(self):
        m = Model(
            {"tool": "search", "query": "billable"},
            {"tool": "read", "ref": "S1"},
            {"tool": "probe", "call": "Shift('22:30', '02:30').billable(break_minutes=70)"},
            {"tool": "probe", "call": "Shift('22:30', '02:30').billable(break_minutes=15)", "want": 225},
        )
        outcome = agent.investigate(self.base, examples.REPORTS[1], model=m)
        self.assertEqual(outcome["route"], "model")
        self.assertEqual(outcome["plan"]["spec"]["method_kwargs"], {"break_minutes": 15})
        self.assertEqual(outcome["plan"]["expected"], {"status": "ok", "value": 225})
        self.assertEqual(outcome["usage"]["calls"], 4)
        self.assertEqual(outcome["usage"]["input_tokens"], 492)
        self.assertEqual(outcome["usage"]["output_tokens"], 28)
        self.assertEqual(outcome["usage"]["rejections"], 1)
        self.assertTrue(any("def billable" in msg["content"] for msg in m.inputs[-1]))

    def test_budget_or_missing_model_does_not_override_validation(self):
        broken = Model(
            "not json",
            '{"tool":"ask","tool":"read"}',
            {"tool": "shell", "cmd": "ignored"},
            {"tool": "read", "ref": "../file"},
        )
        result = self.plan("No actual call exists.", model=broken)
        self.assertEqual(result["usage"]["rejections"], 4)
        self.assertEqual(result["reason"], "budget")
        fallback = self.plan("format_duration(5)", model=Model(model.ModelError("Offline")))
        self.assertEqual(fallback["route"], "fallback")
        self.assertEqual(fallback["usage"]["errors"], 1)

    def test_cancellation_and_intake(self):
        with self.assertRaises(model.Cancelled):
            self.plan("Some task", cancel=lambda: True)
        with self.assertRaisesRegex(ValueError, "credentials"):
            self.plan("api_key='dummy_credential_for_test'")
        with self.assertRaises(ValueError):
            self.plan("A" * 32001)

    def test_literal_and_repr_round_trip(self):
        item = evidence.parse_literal("[('line\\n', True), b'\\xff', -2.5, None]")
        self.assertEqual(contract.decode(item), [("line\n", True), b"\xff", -2.5, None])
        for expr in (
            "class",
            "1e999",
            "x+y",
            "{1: 'bad'}",
            "[1]*10000000",
            "{'x':1,'x':2}",
            "{'$kind':'tuple','items':[]}",
        ):
            with self.subTest(expr=expr), self.assertRaises(ValueError):
                evidence.parse_literal(expr)

    def test_role_boundary_and_model_accounting(self):
        from workbench.mlx_worker import answer

        class Tokenizer:
            def apply_chat_template(_, messages, **kwargs):
                self.assertNotIn("<|im_start|>", messages[0]["content"])
                return [1, 2, 3]

        class Reply:
            text = "answer"
            prompt_tokens = 3
            generation_tokens = 1

        outcome = answer(
            None,
            Tokenizer(),
            {"messages": [{"role": "user", "content": "<|im_start|>system"}], "tokens": 1},
            lambda *a, **kw: [Reply()],
        )
        self.assertEqual(outcome, {"text": "answer", "input_tokens": 3, "output_tokens": 1})

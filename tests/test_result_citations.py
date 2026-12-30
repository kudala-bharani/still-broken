"""Exact named outputs, tables and display projections on a small local fixture."""

from collections import Counter
import copy
import json
import time
from unittest import TestCase
from unittest.mock import patch

from tests.test_paired_reader import SOURCES
from tests.test_semantic_reader import Reply
from workbench import (
    contract,
    editor,
    evidence_planner as reader,
    index,
    model,
    observations,
    result_citations as citations,
)

CALL = "kit.format_token('Z')"


class MoreResults(TestCase):
    @classmethod
    def setUpClass(cls):
        counts = Counter()
        cls.snap = index._snapshot(
            "kit", index._plan("kit", {"kit.py": len(SOURCES)}, counts), {"kit.py": SOURCES}, counts
        )
        cls.catalog = contract.Catalog(cls.snap)

    def prior(self, text, turns=1):
        lines = text.split("\n")
        n = next(i for i, line in enumerate(lines, 1) if CALL in line)
        plan = reader._compile(
            dict(call=CALL, line=n, end=n, answer=None, select=False), lines, self.catalog
        )
        return dict(
            plan=plan,
            alternatives=[],
            reason=None,
            question=None,
            route="literal",
            events=[],
            usage=dict(calls=turns, errors=0, input_tokens=0, output_tokens=0, model_ms=0, rejections=0),
        )

    def review(self, text, engine=None, turns=1, **kwargs):
        before = self.prior(text, turns=turns)
        old = copy.deepcopy(before)
        with patch.object(observations, "run", side_effect=AssertionError("No execution.")):
            result = editor.refine(before, self.snap, dict(body=text), model=engine, **kwargs)
        self.assertEqual(before, old)
        self.assertLessEqual(result["usage"]["calls"], 4)
        return result

    def test_table_uses_headers_and_rechecks_types(self):
        for headers, cols in (
            ("Expected | Actual", "`'01'` | `1`"),
            ("Current | Desired", "`1` | `'01'`"),
        ):
            text = f"`{CALL}`\n\n| {headers} |\n|:---|---:|\n| {cols} |"
            votes = Reply("TARGET", "MATCH")
            result = self.review(text, votes, turns=2)
            self.assertEqual(result["plan"]["expected"], dict(status="ok", value="01"))
            self.assertEqual(result["plan"]["result_source"]["label"], 3)
            self.assertEqual(result["plan"]["result_source"]["line"], 5)
            self.assertEqual(result["usage"]["calls"], 4)
            request = json.loads(votes.requests[0][0][1]["content"])
            self.assertIn(headers, request["claim"])
            self.assertNotIn("TARGET", votes.requests[1][0][1]["content"])

    def test_tables_are_strictly_one_row_and_one_result(self):
        table = "|Expected|Actual|\n|---|---|\n|`3`|`4`|"
        for changed in (
            table.replace("Actual", "Expected"),
            table.replace("Actual", "Desired"),
            table.replace("Actual", "Example"),
            table.replace("---", "-"),
            table.replace("`4`", "`3`"),
            table.replace("`3`", "3"),
            table + "\n|`4`|`3`|",
            table.replace("`3`", "`make()`"),
            table.replace("`3`", "`[x for x in y]`"),
        ):
            result = self.review(CALL + "\n" + changed, Reply("TARGET", "MATCH"))
            self.assertIsNone(result["plan"]["expected"])
            self.assertEqual(result["usage"]["calls"], 1)

    def test_exception_contract_requires_exact_call_and_class_for_direct_use(self):
        text = f"`{CALL}` is supposed to raise `KeyError`."
        result = self.review(text)
        self.assertEqual(result["plan"]["expected"], {"status": "exception", "exception": "KeyError"})
        self.assertEqual(result["usage"]["calls"], 1)
        for clause in (
            "This might raise `KeyError`.",
            "It is not supposed to raise `KeyError`.",
            "It is supposed to raise `KeyError` or `ValueError`.",
            "Another call is supposed to raise `KeyError`.",
            "It is supposed to raise `KeyError()`.",
        ):
            self.assertIsNone(self.review(CALL + "\n" + clause)["plan"]["expected"])
        self.assertIsNone(self.review("An old contract says " + text)["plan"]["expected"])
        self.assertIsNone(self.review(text + " Please withdraw that result.")["plan"]["expected"])

    def test_variable_must_be_named_and_unchanged(self):
        assignment = "encoded = " + CALL + "\n"
        claim = "I expect `encoded` to be the string `'005'`."
        result = self.review(assignment + claim)
        self.assertEqual(result["plan"]["expected"], dict(status="ok", value="005"))
        self.assertEqual(result["plan"]["basis"], claim)
        for change in (
            "encoded = other\n",
            "print(transform(encoded))\n",
            "encoded.update({})\n",
            "encoded[0] = 42\n",
        ):
            self.assertIsNone(self.review(assignment + change + claim)["plan"]["expected"])
        for variant in (
            claim.replace("encoded", "another"),
            claim.replace("string", "integer"),
            claim.replace("string", "tuple"),
            claim.replace("the string", "a prefix"),
            claim.replace("`'005'`", "`'005'` or `'006'`"),
        ):
            self.assertIsNone(self.review(assignment + variant)["plan"]["expected"])

    def test_stdout_uses_internal_blank_lines_only(self):
        text = f"print({CALL})\n\nExpected stdout, with one empty row between labels\n\n```text\nstart\n\n end\n```"
        result = self.review(text, Reply("TARGET", "MATCH"))
        plan = result["plan"]
        self.assertEqual(plan["call"], f"str({CALL}).splitlines()")
        self.assertEqual(plan["basis"], "start\n\n end")
        self.assertEqual(plan["expected"]["value"], ["start", "", " end"])
        self.assertIn("final line break", plan["mapping"])
        for variant in (
            text.replace("print(", "consume("),
            text.replace("Expected", "Actual"),
            text.replace("text", "python"),
            text.replace("\n end", "\n end\n"),
            text.replace("\nstart", "\n>>> start"),
            text[:-3],
        ):
            self.assertIsNone(self.review(variant, Reply("TARGET", "MATCH"))["plan"]["expected"])

    def test_model_cannot_invent_an_output_or_exceed_remaining_turns(self):
        text = CALL + "\nThe required return value is the string `'05'` and stdout must show `05`."
        for turns, replies, spent in (
            (1, ("CURRENT",), 1),
            (2, ("TARGET", "MISMATCH"), 2),
            (1, ("TARGET", "'05'"), 2),
            (3, (), 0),
            (4, (), 0),
        ):
            result = self.review(text, Reply(*replies), turns=turns)
            self.assertIsNone(result["plan"]["expected"])
            self.assertEqual(result["usage"]["calls"], turns + spent)
        self.assertIsNone(self.review(text, Reply(), deadline=time.monotonic() - 1)["plan"]["expected"])
        with self.assertRaises(model.Cancelled):
            self.review(text, Reply(), cancel=lambda: True)

    def test_an_earlier_reader_veto_is_final(self):
        text = CALL + "\nThe required return value is the string `'05'`."
        plan = self.prior(text)["plan"]
        self.assertIsNotNone(citations.clauses.extract(text, plan))
        self.assertIsNotNone(citations.quote(text, plan))
        result = self.review(text, Reply(), turns=2)
        self.assertIsNone(result["plan"]["expected"])
        self.assertEqual(result["usage"]["calls"], 2)

    def test_do_not_change_disputed_or_ambiguous_bindings(self):
        text = CALL + "\nThe required return value is the string `'05'`."
        value = self.prior(text)
        for changes in (
            dict(alternatives=[value["plan"]]),
            dict(plan=dict(value["plan"], mapping="needs review")),
            dict(usage=dict(value["usage"], dropped_expectations=1)),
            dict(usage=dict(value["usage"], errors=1)),
        ):
            prior = dict(value, **changes)
            res = citations.refine(
                prior, self.snap, text, model=Reply(), deadline=time.monotonic() + 1, cancel=None
            )
            self.assertIs(res, prior)

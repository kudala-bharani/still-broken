"""Offline checks for the connection between an assertion, its input and the quoted report."""

from collections import Counter
import json
import unittest
from unittest.mock import patch

from workbench import index, investigator, model

SOURCE = b"""def read(value):
    return value

def label(value):
    return str(value)

class Book:
    def update(self, value):
        self.value = value

    def read(self):
        return self.value
"""


class Probe:
    name = "mock"

    def __init__(self, call):
        self.response = json.dumps({"tool": "probe", "call": call, "line": 2})

    def complete(self, messages, **kwargs):
        return model.Completion(self.response, 1, 1, 1)


def sessions(actual, expected):
    return f"""Actual:
```pycon
>>> {actual}
4
```
Expected:
```pycon
>>> {expected}
5
```"""


class AssertionAudit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        skipped = Counter()
        plan = index._plan("book", {"book.py": len(SOURCE)}, skipped)
        cls.snapshot = index._snapshot("book", plan, {"book.py": SOURCE}, skipped)

    def proposals(self, report, engine=None):
        with patch("workbench.isolate.run", side_effect=AssertionError("Planning must not run a probe")):
            result = investigator.investigate(self.snapshot, {"body": report}, model=engine)
        return [p for p in [result["plan"], *result["alternatives"]] if p]

    def assert_no_expectation(self, report):
        for proposal in self.proposals(report):
            self.assertIsNone(proposal["expected"], proposal)
            self.assertEqual(proposal["basis"], "")

    def test_prompted_input_survives_a_printed_assignment(self):
        report = ">>> x = 1\n>>> print(status)\nx = 100\n>>> assert book.read(x) in (1, 2)"
        (plan,) = self.proposals(report)
        self.assertEqual(plan["call"], "book.read(1) in (1, 2)")
        self.assertEqual(plan["line"], 4)
        self.assertEqual(plan["basis"], report.splitlines()[3])
        self.assertIs(plan["expected"]["value"], True)

    def test_model_cannot_reintroduce_printed_calls(self):
        for call in ("book.Book()", "book.read(99)"):
            with self.subTest(call=call):
                self.assertEqual(self.proposals(">>> print(status)\n" + call, Probe(call)), [])

    def test_expected_session_must_match_the_input(self):
        report = sessions("book.read(1)", "book.read(1)")
        (plan,) = self.proposals(report)
        self.assertEqual(plan["call"], "book.read(1)")
        self.assertEqual(plan["expected"], {"status": "ok", "value": 5})
        self.assertEqual(plan["line"], 8)
        self.assertIn(">>> book.read(1)\n5", plan["basis"])
        self.assertIn(plan["basis"], report)
        self.assert_no_expectation(sessions("book.read(1)", "book.read(2)"))

    def test_printed_digits_are_not_a_typed_integer_return(self):
        printed = "print(book.label(1))"
        for original in ("book.label(1)", printed):
            with self.subTest(original=original):
                for plan in self.proposals(sessions(original, printed)):
                    if plan["expected"] is not None:
                        self.assertEqual(plan["call"], "str(book.label(1))")
                        self.assertEqual(plan["expected"], {"status": "ok", "value": "5"})

    def test_no_stale_literal_or_receiver_across_mutations(self):
        for report in (
            "items = [1]\nitems.append(2)\nassert book.read(items) == [1, 2]",
            "items = [1]\nitems.append(2)\nassert len(book.read(items)) == 2",
            "b = book.Book()\nb.update(2)\nassert b.read() == 2",
        ):
            with self.subTest(report=report):
                self.assert_no_expectation(report)

    def test_identically_named_report_function_is_not_project_code(self):
        self.assert_no_expectation("def read(x): return x\nassert read(5) in (4, 5)")

    def test_unittest_evidence_requires_unmodified_bindings(self):
        case = """import unittest
from book import read
class ReadTest(unittest.TestCase):
    def test_read(self):
        items = [1]
        self.assertIn(len(read(items)), (2, 3))"""
        (plan,) = self.proposals(case)
        self.assertEqual(plan["call"], "len(book.read([1])) in (2, 3)")
        self.assertIs(plan["expected"]["value"], True)
        self.assertEqual(plan["basis"], case.splitlines()[-1])
        for change in ("ignored = items.append(2)", "self = another_checker"):
            with self.subTest(change=change):
                self.assert_no_expectation(
                    case.replace("self.assertIn", change + "\n        self.assertIn")
                )

    def test_comment_must_still_describe_this_call(self):
        report = "book.read(1)\n# Expected: :ok:"
        (plan,) = self.proposals(report)
        self.assertEqual(plan["expected"], {"status": "ok", "value": ":ok:"})
        self.assertEqual(plan["basis"], "# Expected: :ok:")
        for ambiguous in (
            "book.read(1)\n# For book.read(2):\n# Expected: :ok:",
            report + "\nbook.read(1)\n# Expected: :other:",
        ):
            with self.subTest(ambiguous=ambiguous):
                self.assert_no_expectation(ambiguous)

    def test_either_string_needs_a_local_unambiguous_subject(self):
        statement = "The expected string is either 'A' or 'B'."
        (plan,) = self.proposals("book.read(1)\n" + statement)
        self.assertEqual(plan["call"], "str(book.read(1)) in ('A', 'B')")
        self.assertEqual(plan["basis"], statement)
        self.assertIs(plan["expected"]["value"], True)
        for context in ("For book.read(2), ", "other(2)\n", "The log says: "):
            with self.subTest(context=context):
                self.assert_no_expectation(
                    "book.read(1)\n" + context + statement[0].lower() + statement[1:]
                )


if __name__ == "__main__":
    unittest.main()

"""Regression cases for the live editor, separate from historical first attempts."""

from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch

from workbench import editor, service

A = "assert shiftlog.elapsed_minutes('23:45', '00:15') == 30"
B = "assert shiftlog.format_duration(75) == '1:15'"
BUG = A.replace("== 30", "== -1410")


class LiveEditor(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.snap = service.open_project().base

    def propose(self, body, title="A duration over midnight"):
        report = {"title": title, "body": body}
        with patch.object(service.isolate, "run", side_effect=AssertionError("No pre-review execution")):
            return editor.investigate(self.snap, report)

    def test_assertions_under_an_observed_heading_are_not_expectations(self):
        for label in (
            "Current (incorrect) behavior",
            "### Actual output",
            "**Observed behavior**",
            "What actually happens",
            "Existing assertion:",
            "This test currently passes",
        ):
            with self.subTest(label=label):
                result = self.propose(label + "\n```py\n" + BUG + "\n```\nIt should be 30.")
                self.assertIsNone(result["plan"]["expected"])
                self.assertIn("behavior", result["plan"]["mapping"])
                self.assertEqual(result["usage"]["dropped_expectations"], 1)
                self.assertNotIn("draft", result)

    def test_current_value_mentioned_in_another_section_is_harmless(self):
        for label in ("Wrong branch in overnight shift logic", "Wrong input is selected"):
            result = self.propose(
                "Actual output\n```text\n-1410\n```\n\nExpected behavior\n```py\n" + A + "\n```", label
            )
            self.assertEqual(result["plan"]["expected"], {"status": "ok", "value": 30})
            self.assertEqual(result["usage"]["dropped_expectations"], 0)
            self.assertEqual(result["plan"]["basis"], A)

    def test_retracted_figure_does_not_become_the_answer(self):
        example = "For `shiftlog.elapsed_minutes('23:45','00:15')` I originally filed expected `30`, actual `-1410`. "
        for phrase in (
            "Please disregard the expected number.",
            "Discard my proposed value.",
            "I retract that figure.",
            "That expected number was outdated.",
        ):
            with self.subTest(phrase=phrase):
                result = self.propose(example + phrase)
                self.assertIsNone(result["plan"]["expected"])
                self.assertEqual(result["plan"]["basis"], "")
                self.assertEqual(result["usage"]["dropped_expectations"], 1)
                self.assertIn("withdrawn", result["plan"]["mapping"])

    def test_explicit_order_identifies_which_assertion_fails(self):
        for qualifier in ("The second one fails.", "Our last assertion is failing."):
            result = self.propose(qualifier + "\n```py\n" + A + "\n" + B + "\n```")
            self.assertEqual(result["plan"]["basis"], B)
            self.assertEqual(result["plan"]["expected"], {"status": "ok", "value": "1:15"})
            self.assertEqual([r["basis"] for r in result["alternatives"]], [A])
            self.assertEqual(result["usage"]["calls"], 0)
            self.assertIn("identifies", result["plan"]["mapping"])

    def test_unrelated_ordinals_do_not_change_order(self):
        for qualifier in (
            "We need this in the second release.",
            "The first fails and the second fails.",
            "The third test fails.",
            "`the last test fails` is the saved name.",
        ):
            result = self.propose(qualifier + "\n```py\n" + A + "\n" + B + "\n```")
            self.assertIsNone(result["plan"])
            self.assertEqual(result["reason"], "context")
            self.assertEqual([r["basis"] for r in result["alternatives"]], [A, B])

    def test_ambiguous_earlier_context_respects_nearer_label(self):
        find = editor._section
        self.assertEqual(find(["Actual", "Expected", "```python", A], 3), "target")
        self.assertEqual(find(["Expected", "```python", "# Current behavior", BUG], 3), "current")
        self.assertIsNone(find(["Actual", "```python", BUG, "```", "```py", A], 5))
        self.assertEqual(find(["### Current behavior", "~~~python", "import shiftlog", BUG], 3), "current")

    def test_closely_cited_current_values_are_removed_by_type(self):
        text = "I currently see `3`. I need `4`."
        row = dict(
            line=1,
            call="shiftlog.elapsed_minutes('12:01', '12:05')",
            expected=dict(status="ok", value=3),
            basis=text,
            evidence="input",
        )
        prior = {
            "plan": row,
            "alternatives": [dict(row, expected=dict(status="ok", value=4))],
            "events": [dict(stage="read")],
            "usage": {"calls": 2},
            "draft": {},
            "suggestion": {},
        }
        old = deepcopy(prior)
        value = editor.protect(prior, {"body": text})
        self.assertEqual(prior, old)
        self.assertIsNone(value["plan"]["expected"])
        self.assertEqual(value["alternatives"][0]["expected"]["value"], 4)
        self.assertNotIn("draft", value)
        self.assertNotIn("suggestion", value)
        self.assertEqual(value["usage"], {"calls": 2, "dropped_expectations": 1})
        self.assertEqual(editor.protect(value, {"body": text})["usage"], value["usage"])

"""Reviewing another report example keeps its typed expectation and source quote."""

import json
import unittest
from unittest.mock import patch

from workbench import service


class AlternativeDraftTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.project = service.open_project()

    def setUp(self):
        self.enterContext(patch.object(service.isolate, "available", return_value={"available": False}))
        self.worker = self.enterContext(patch.object(service.isolate, "run", side_effect=AssertionError))
        self.app = service.Service(self.project, with_model=False)
        self.addCleanup(self.app.close)

    def analyze(self, body):
        # Run the planning callback synchronously with no model, server or executor.
        with patch.object(self.app, "_submit", side_effect=lambda kind, values, build: build(None, None)):
            data = self.app.dispatch({"op": "investigate", "report": {"body": body}})
        return json.loads(json.dumps(data))

    def prepare(self, choice):
        fields = {k: choice[k] for k in ("call", "kind", "literal")}
        preview = self.app.dispatch({"op": "prepare", **fields})
        self.assertEqual({k: preview[k] for k in fields}, fields)
        self.assertEqual(preview["expected"], choice["expected"])
        self.assertIsNotNone(preview["ticket"])
        self.assertNotIn("ticket", choice)
        self.worker.assert_not_called()
        return preview

    def test_selecting_a_different_assertion_preserves_both_proposals(self):
        first = 'assert shiftlog.elapsed_minutes("23:45", "00:15") == 30  # fails'
        second = 'assert shiftlog.format_duration(75) == "1:15"'
        result = self.analyze(first + "\n" + second)
        main = result["draft"]
        (other,) = result["alternatives"]
        self.assertEqual((other["kind"], other["literal"]), ("value", "'1:15'"))
        self.assertEqual((other["line"], other["evidence"], other["basis"]), (2, second, second))
        self.assertIn("'1:15'", self.prepare(other)["test"]["source"])
        self.assertEqual(main["literal"], "30")
        self.assertEqual(result["plan"]["line"], 1)
        self.assertEqual(self.prepare(main)["test"], main["test"])

    def test_user_selection_after_abstention_distinguishes_python_literals_and_observations(self):
        result = self.analyze(
            "assert shiftlog.format_duration(34) == (None, True, 3)\n"
            "shiftlog.format_duration(-1)\n# Expected: ValueError\n"
            "shiftlog.format_duration(4)"
        )
        self.assertIsNone(result["plan"])
        self.assertNotIn("draft", result)
        choices = {item["kind"]: item for item in result["alternatives"]}
        self.assertEqual(set(choices), {"value", "exception", "observe"})
        self.assertEqual(choices["value"]["literal"], "(None, True, 3)")
        self.assertEqual(choices["exception"]["literal"], "ValueError")
        self.assertIn("Expected: ValueError", choices["exception"]["basis"])
        self.assertEqual(choices["observe"]["literal"], "")
        for kind, item in choices.items():
            with self.subTest(kind=kind):
                self.assertEqual(self.prepare(item)["test"] is None, kind == "observe")

    def test_preserves_the_reason_for_a_mapped_expectation(self):
        result = self.analyze(
            'assert shiftlog.elapsed_minutes("23:45", "00:15") == 30  # fails\n'
            "shiftlog.format_duration(75)\n# Expected: :ok:"
        )
        (choice,) = result["alternatives"]
        self.assertTrue(choice["mapping"])
        self.assertEqual(choice["basis"], "# Expected: :ok:")
        self.assertEqual(self.prepare(choice)["literal"], "':ok:'")


if __name__ == "__main__":
    unittest.main()

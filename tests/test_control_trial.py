from copy import deepcopy
import unittest
from unittest.mock import patch

from benchmarks.grounding import control_trial as trial


class DiagnosticTests(unittest.TestCase):
    def test_separate_groups_and_negative_controls(self):
        with patch("urllib.request.urlopen", side_effect=AssertionError("Network not expected")):
            for name, answers, misses, declines, unsupported, with_rules in [
                ("development", 29, 11, 50, 0, 8),
                ("replication", 18, 12, 29, 1, 13),
            ]:
                with self.subTest(name):
                    metrics = trial.check("model", sample=name)["repo-v8"]
                    self.assertEqual(metrics["correct"], answers)
                    self.assertEqual(metrics["missed"], misses)
                    self.assertEqual(metrics["declined"], declines)
                    self.assertEqual(metrics["unsupported"], unsupported)
                    self.assertEqual(metrics["wrong"], 0)
                    self.assertEqual(trial.check("literal", sample=name)["repo-v8"]["correct"], with_rules)
                    reports = trial.read("reports.json", name)
                    self.assertTrue(all(set(r) == {"title", "body", "id"} for r in reports))
                    self.assertTrue(
                        set(r["id"] for r in reports).isdisjoint(
                            {
                                r["id"]
                                for r in trial.read(
                                    "reports.json",
                                    "replication" if name == "development" else "development",
                                )
                            }
                        )
                    )

    def test_typed_literals_inputs_and_exception_classes(self):
        for target, got, kind in [
            ("False", "0", "wrong"),
            ("['a']", "['a']", "correct"),
            ("None", None, "missed"),
            ("True", "print(1)", "wrong"),
            ("raises ValueError", "raises ValueError", "correct"),
            ("raises ValueError", "raises TypeError", "wrong"),
            ("(4, 2)", "[4, 2]", "wrong"),
        ]:
            self.assertEqual(trial.classify([("loom.convert(0)", target)], "loom.convert( 0 )", got), kind)
        self.assertEqual(trial.classify([("loom.convert(False)", "1")], "loom.convert(0)", "1"), "wrong")
        self.assertEqual(trial.classify([], None, None), "declined")
        self.assertEqual(trial.classify([], "loom.render('hi')", "'hi'"), "unsupported")

    def test_order_budget_and_error_counts(self):
        model = trial.read("model.json", "replication")
        with self.assertRaisesRegex(ValueError, "predictions"):
            trial.scores(model[::-1], "model", "replication")
        with self.assertRaisesRegex(ValueError, "predictions"):
            trial.scores(model, "model", "development")
        for values in (dict(calls=True), dict(calls=5), dict(errors=1)):
            row = deepcopy(model)
            row[1].update(values)
            with self.assertRaisesRegex(ValueError, "budget"):
                trial.scores(row, "model", "replication")

    def test_late_setup_guard_suppresses_only_unsafe_example_in_pair(self):
        selected = [
            r for r in trial.read("reports.json", "replication") if r["id"] in ("rep-006", "rep-060")
        ]
        keep = []
        predictions = list(trial.predictions(selected, after_review=keep))
        self.assertEqual(keep, [True, False])
        # Preserve the erroneous prediction in the evaluated archive.
        self.assertEqual(predictions[-1]["expected"], "0")
        self.assertEqual(predictions[-1]["call"], "loom.Box(0).read()")
        self.assertTrue(predictions[-1] in trial.read("literal.json", "replication"))

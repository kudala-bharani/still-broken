"""Regression tests for the public explanations of blocked GitHub replays."""

import unittest
from copy import deepcopy
from types import SimpleNamespace

from benchmarks.grounding import diagnostics as diag
from workbench import experiment


def run(result):
    if isinstance(result, str):
        return {"status": "error", "detail": result, "backend": "macos"}
    return {"status": "ok", "value": result, "backend": "macos"}


def report(*attempts):
    return experiment.summarize([run(item) for item in attempts], None)


class RunDiagnosticsTests(unittest.TestCase):
    def test_both_attempts_must_support_label(self):
        for detail, code in diag.REASONS.items():
            self.assertEqual(diag.label(report(detail, detail), None), code)
            self.assertEqual(diag.label(report(detail, 1), None), "other")
        self.assertEqual(
            diag.label(report("Unsupported return value.", "Package import failed."), None), "other"
        )
        self.assertEqual(diag.label(report(7, 8), None), "disagreement")
        self.assertIsNone(diag.label(report(8, 8), None))

    def test_never_copy_private_detail(self):
        for text in (
            "/Users/somebody/private/project",
            "Package import failed. -- my.lib",
            "The two runs disagreed.",
        ):
            self.assertEqual(diag.label(report(text, text), None), "other")

    def test_inconsistent_or_missing_runs(self):
        tampered = report(1, 2)
        tampered["detail"] = "Package import failed."
        for side in (report(1), report(1, 2, 3), tampered):
            with self.assertRaises(ValueError):
                diag.label(side, None)

    def test_associate_only_with_exact_receipt(self):
        left = report(42, 42)
        right = report("Package import failed.", "Package import failed.")
        sides = [
            ("base", SimpleNamespace(digest="a" * 64), left),
            ("target", SimpleNamespace(digest="b" * 64), right),
        ]
        receipt = experiment._receipt({}, None, sides, None, "inconclusive")
        result = dict(base=left, target=right, receipt=receipt, verdict="inconclusive")
        row = dict(
            proposal="1" * 16,
            receipt=receipt["sha256"],
            stable=[True, False],
            verdict="inconclusive",
            matches=[None, None],
        )
        self.assertEqual(diag.derive(row, result), [None, "import"])
        diag.check(row, {row["receipt"]: [None, "import"]})
        for labels in (
            [],
            ["import", None],
            [None, ""],
            [None, None],
            ["other", "import"],
            [None, "arbitrary text"],
        ):
            with self.assertRaises(ValueError):
                diag.check(row, {row["receipt"]: labels})
        altered = deepcopy(result)
        altered["receipt"]["snapshots"][1]["runs"] = 1
        for other in (altered, dict(result, base=right), dict(result, verdict="changed_to_expected")):
            with self.assertRaises(ValueError):
                diag.derive(row, other)

    def test_reason_does_not_override_failed_review(self):
        base = dict(
            status="ok",
            proposal="a",
            receipt="b",
            scope="value",
            stable=[False, False],
            votes=[["yes", "yes"]] * 2,
        )
        labels = {"b": ["import", "import"]}
        self.assertEqual(diag.stage(base, labels), "import")
        self.assertEqual(diag.stage(dict(base, votes=[["yes", "no"]] * 2), labels), "answer_disputed")
        self.assertEqual(
            diag.stage(dict(base, scope="open", votes=[["yes", "open"]] * 2), labels), "no_answer"
        )
        self.assertEqual(
            diag.stage(dict(base, scope="open", votes=[["no", "open"]] * 2), labels), "call_disputed"
        )

    def test_first_problems_on_the_development_data(self):
        counts = diag.audit()
        self.assertEqual(counts["G"], dict(full=7, narrow=4, **{"import": 5}))
        combined = counts["G"] + counts["H"] + counts["I"] + counts["J"]
        self.assertEqual(
            combined,
            {
                "full": 17,
                "narrow": 14,
                "import": 19,
                "probe": 1,
                "call_disputed": 3,
                "no_call": 9,
                "no_answer": 13,
                "source_error": 2,
            },
        )

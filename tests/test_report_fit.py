"""An issue may specify a requirement but exceed the reader's call grammar."""

import unittest
from benchmarks.grounding import report_fit as fit


class ReportFit(unittest.TestCase):
    def test_different_reviewer_questions(self):
        counts = fit.audit()
        self.assertEqual(counts["reports"], 25)
        self.assertEqual(counts["agreement"]["input"]["yes"], 18)
        self.assertEqual(counts["agreement"]["bounded"]["yes"], 4)
        self.assertEqual(counts["agreement"]["answer"]["yes"], 23)
        self.assertEqual(len(counts["input_with_requirement"]), 16)
        self.assertEqual(counts["simple_with_requirement"], ["N13", "N20", "N24"])

    def test_incomplete_or_incoherent_votes(self):
        label = ["N01"]
        choice = dict(case=label[0], input=["no", "yes"], bounded=["no", "yes"], answer=["yes", "unclear"])
        counts = fit.summarize([choice], label)
        self.assertEqual(counts["simple_with_requirement"], [])
        self.assertEqual(counts["agreement"]["answer"], {"disagree": 1})
        for bad in (
            [],
            [choice, choice],
            [dict(choice, answer=["yes"])],
            [dict(choice, bounded=["yes", "yes"])],
            [dict(choice, extra="text")],
        ):
            with self.assertRaises(ValueError):
                fit.summarize(bad, label)

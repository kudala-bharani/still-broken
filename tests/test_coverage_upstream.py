"""Merged assertions are external evidence for the HTML only."""

from copy import deepcopy
from unittest import TestCase

from benchmarks import coverage_upstream as evidence
from benchmarks.evidence_data import load


class PublicAssertions(TestCase):
    def test_coverage_includes_the_rejected_and_inconclusive_examples(self):
        data = evidence.validate(load(evidence.DATA))
        self.assertEqual([len(g) for g in data["merged"].values()], [97, 48])
        self.assertEqual(
            [
                sum(r["status"] == category for r in data["cases"])
                for category in ("literal", "related", "unlinked")
            ],
            [5, 6, 10],
        )
        rows = [r["comparison"] for r in data["cases"] if r["status"] == "literal"]
        self.assertEqual(
            [sum(len(r[k]) for r in rows) for k in ("same", "different", "symptom")], [50, 30, 9]
        )
        self.assertEqual(sum(r["also_attributes"] for r in rows), 1)
        self.assertTrue(all(set(r["symptom"]) <= set(r["different"]) for r in rows))
        self.assertEqual(sum(r["symptom"] == r["different"] for r in rows), 3)

    def test_reject_duplicate_measurement_or_relabeling(self):
        data = load(evidence.DATA)
        for field in ("same", "symptom"):
            copied = deepcopy(data)
            case = next(r for r in copied["cases"] if r["number"] == 1712)
            case["comparison"][field].append("3.11.3")
            with self.subTest(field=field), self.assertRaises(ValueError):
                evidence.validate(copied)
        data["cases"][0]["pr"] = 1
        with self.assertRaises(ValueError):
            evidence.validate(data)

    def test_comparison_parses_literals_only_and_keeps_spaces(self):
        inputs = {"operation": "render", "extensions": [], "source": "text  "}
        text = "raise RuntimeError('never import source')\nclass Example(TestCase):\n    def test_run(self):\n        self.assertMarkdownRenders('text  ', '<p>text</p>')\n"
        compare = evidence.literal_html
        self.assertEqual(compare(text, "test_run", inputs), ("<p>text</p>", 4, 4, False))
        for invalid in (
            text.replace("'text  '", "'text'"),
            text.replace("'<p>text</p>'", "computed_output()"),
            text.replace("'<p>text</p>'", "'<p>text</p>', extensions=['tables']"),
            text.replace("test_run", "other"),
        ):
            with self.assertRaises(ValueError):
                compare(invalid, "test_run", inputs)
        with self.assertRaises(ValueError):
            compare(text, "test_run", {**inputs, "extensions": ["toc", "attr_list"]})

    def test_no_live_read_for_a_related_fixture(self):
        row = next(r for r in load(evidence.DATA)["cases"] if r["status"] == "related")
        with self.assertRaisesRegex(ValueError, "comparable"):
            evidence.replay(row)

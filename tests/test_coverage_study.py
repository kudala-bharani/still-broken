"""Regression checks on compact benchmark records. No network access."""

from __future__ import annotations

from copy import deepcopy
import unittest
from unittest.mock import patch

from benchmarks import coverage
from benchmarks.coverage_labels import release_labels
from benchmarks.coverage_score import affected, labels, reproductions


class Seals(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.first = coverage.read_study("holdout")

    def test_recover_pre_review_seals(self):
        self.assertEqual(coverage.verify_packets(self.first), (87, 62))
        self.assertEqual(self.first["scores"]["development"]["original"], 0)
        self.assertEqual(self.first["scores"]["holdout"]["combined"], 5)

    def test_rejects_rewriting_predictions_fit_and_symptoms(self):
        for field in ("input_sha256", "reviews", "observed", "symptom"):
            changed = deepcopy(self.first)
            item = next(
                r["example"]
                for r in changed["groups"]["holdout"]
                if r.get("example") and reproductions(r["example"])
            )
            if field == "reviews":
                item["reviews"][0]["fit"] = "partial"
            elif field == "symptom":
                item["reviews"][1]["symptom"] = []
            elif field == "observed":
                item["observed"].pop()
            else:
                item[field] = "e" * 64
            with self.subTest(field), self.assertRaises(ValueError):
                coverage.verify_packets(changed)

    def test_a_development_build_is_never_a_stable_pin(self):
        with release_labels():
            item = {"reviews": [labels("exact|1.2.3.dev0")] * 2}
            self.assertEqual(affected(item), "1.2.3.dev0")
            self.assertNotEqual(affected(item), "1.2.3")
        with self.assertRaises(ValueError):
            labels("exact|1.2.3.dev0")

    def test_no_raw_text_no_unknown_pins_no_skipped_runs(self):
        row = deepcopy(next(r for r in self.first["groups"]["holdout"] if r.get("example")))
        with self.assertRaises(ValueError):
            coverage.validate_row({**row, "body": "extra content"}, set())
        with self.assertRaises(ValueError):
            coverage.validate_row({**row, "skip": True, "baseline": "withheld"}, set())
        with self.assertRaises(ValueError):
            coverage.validate_row(row, {row["example"]["key"]})
        row["example"]["failed"].append("0.0.0")
        with self.assertRaises(ValueError):
            coverage.validate_row(row, set())

    def test_withheld_or_unknown_replay_never_fetches(self):
        skipped = next(r for r in self.first["groups"]["holdout"] if r["skip"])
        with patch.object(coverage.public_sources, "fetch", side_effect=AssertionError):
            for value in ("unknown/study#1", f"{skipped['repo']}#{skipped['number']}"):
                with self.assertRaises(ValueError):
                    coverage.replay(self.first, value)

"""The measurement loop should never silently compare different primary plans."""

from __future__ import annotations

import unittest
from unittest.mock import patch

from benchmarks import workbench_timings as timing


class TimingChecks(unittest.TestCase):
    def test_interleaved_counts_and_no_input_retention(self):
        def plan(data):
            result = dict(probe_id=None, params={}, reported_version=None, status="clarify")
            if data["review_fit"]:
                result["fit_review"] = {"excerpt": "private"}
            return result

        with (
            patch.object(timing.service, "analyze", side_effect=plan),
            patch.object(
                timing.service, "bootstrap", return_value={"catalog": timing.service.runner.catalog()}
            ),
            patch.object(timing, "related", side_effect=lambda data: {"package": data["package"]}),
        ):
            result = timing.measure(2)
        self.assertEqual(result["reports"], 90)
        self.assertEqual(result["disagreements"], 90)
        self.assertNotIn("private", str(result))
        self.assertTrue(all(result["warm"][m]["calls"] == 180 for m in ("local", "reviewed", "search")))
        self.assertEqual(result["warm"]["search_click"]["calls"], 90)

    def test_invalid_round_count(self):
        for rounds in [0, -4, 101]:
            with self.assertRaises(ValueError):
                timing.measure(rounds)

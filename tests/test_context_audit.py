"""Regression checks for the optional within-file matches."""

from __future__ import annotations

from copy import deepcopy
import json
import unittest
from unittest.mock import patch

from benchmarks import context_audit as audit


class ContextTests(unittest.TestCase):
    def test_budget_and_identity_are_derived_from_old_definitions(self):
        with patch.object(audit.location, "public_issues", side_effect=AssertionError):
            result = audit.load_results()
        self.assertTrue(result["post_hoc"])
        self.assertEqual(result["n"], 49)
        keyword = result["methods"]["keyword"]
        self.assertEqual(
            keyword,
            dict(
                leading=7,
                expanded=10,
                first_file=6,
                leading_count=147,
                expanded_count=433,
                gained=[2945, 2986, 3019],
            ),
        )
        self.assertEqual(result["methods"]["dense"]["expanded"], 2)
        self.assertEqual(result["methods"]["hybrid"]["expanded"], 9)
        self.assertEqual(len(result["additional"]), 49)
        self.assertTrue(
            all(
                name.startswith("tests/test_") and "::" in name
                for row in result["additional"].values()
                for groups in row.values()
                for names in groups
                for name in names
            )
        )

    def test_rejects_invalid_references_and_unmatched_reports(self):
        data = json.loads(audit.ARCHIVE.read_bytes())
        base = audit.location_audit.load_results()
        key = str(base["rows"][0]["number"])
        for bad in ([True], [1, 2, 3], [-1], [1, 1], [1_000_000]):
            changed = deepcopy(data)
            changed["additional"][key]["keyword"][0] = bad
            with self.assertRaises(ValueError):
                audit.summarize(changed, base)
        with self.assertRaisesRegex(ValueError, "Missing"):
            audit.rank_groups({})
        with self.assertRaisesRegex(ValueError, "changed"):
            audit.rank_groups({int(key): {"title": "Rewritten", "body": ""}})

    def test_refresh_does_not_expose_the_issue_snapshot(self):
        with (
            patch.object(audit.location, "public_issues", return_value={"private": "contents"}),
            patch.object(audit, "rank_groups", return_value=json.loads(audit.ARCHIVE.read_bytes())),
        ):
            self.assertNotIn("contents", json.dumps(audit.load_results(refresh=True)))
        with (
            patch.object(audit.location, "public_issues", return_value={}),
            patch.object(audit, "rank_groups", return_value={}),
            self.assertRaisesRegex(ValueError, "rankings"),
        ):
            audit.load_results(refresh=True)

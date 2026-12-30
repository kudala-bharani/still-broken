"""Check the out-of-catalog study with neither reports nor public code on disk."""

import copy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from benchmarks import transfer, transfer_score as score


class TransferTests(unittest.TestCase):
    def setUp(self):
        self.data = transfer.load_results()

    def test_six_methods_one_outcome_per_issue(self):
        rows = self.data["rows"]
        self.assertEqual(len(rows), 80)
        self.assertEqual(self.data["distinct"]["n"], 79)
        self.assertEqual(self.data["reachable"]["n"], 78)
        self.assertEqual(self.data["single"]["n"], 55)
        self.assertTrue(self.data["exceeds_baselines"])
        self.assertEqual(self.data["all"]["paired"]["names"], {"gains": 7, "losses": 2})
        self.assertEqual(
            [self.data["all"]["methods"][m]["top3"] for m in score.METHODS], [20, 35, 51, 56, 46, 58]
        )
        for r in rows:
            self.assertFalse(set(r) & {"body", "text", "title", "author"})
        self.assertEqual(sum(not r["predictions"]["keyword"] for r in rows), 2)

    def test_one_oversize_report_still_counts(self):
        model = object.__new__(score.Experiment)
        model.largest = ["example"]
        entry = model.predict("Hello", "X" * 32001)
        self.assertEqual(entry["largest"], ["example"])
        self.assertFalse(any(entry[k] for k in score.METHODS[1:]))
        result = score.score([{"paths": ["example", "example2"], "predictions": entry}])
        self.assertEqual(result["n"], 1)
        self.assertEqual(result["methods"]["keyword"]["mrr10"], 0)
        self.assertEqual(result["methods"]["largest"]["top3"], 1)

    def test_refreshed_text_must_match_before_prediction(self):
        model = Mock()
        a, b, c, d = copy.deepcopy(self.data["rows"][:4])
        a["input_sha256"] = b["input_sha256"] = transfer.field.sha("hello")
        model.predict.side_effect = [a["predictions"], {}]
        reports = {r["number"]: {"title": "hello", "body": None} for r in [a, b, c]}
        self.assertEqual(
            transfer.compare([a, b, c, d], reports, model), dict(same=1, drift=1, changed=1, missing=1)
        )
        self.assertEqual(model.predict.call_count, 2)

    def test_unchecked_archive_and_modified_study_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "archive"):
            transfer.archive_index(b"not a real checkout")
        with tempfile.TemporaryDirectory() as d:
            file = Path(d) / "rankings.json"
            file.write_bytes(b"{}")
            with patch.object(transfer, "RESULTS", file), self.assertRaisesRegex(ValueError, "changed"):
                transfer.load_results()
            with self.assertRaisesRegex(ValueError, "checkout"):
                transfer.verify_history(Path(d), self.data["rows"])

    def test_local_diff_requires_matching_targets_and_commit_reference(self):
        issue = self.data["rows"][0]
        with tempfile.TemporaryDirectory() as d:
            repo = Path(d)
            (repo / ".git").mkdir()
            message = "fixes #" + str(issue["number"])
            git = ["parent " + issue["parent1"], "\0".join(issue["paths"] + ["docs/about.rst", ""])]
            with patch.object(
                transfer,
                "_git",
                side_effect=git + ["commit message\n\n" + message] * len(issue["reference_commits"]),
            ):
                transfer.verify_history(repo, [issue])
            for records in (
                ["parent unavailable"],
                [git[0], "nonexistent.py"],
                git + ["missing reference"],
            ):
                with patch.object(transfer, "_git", side_effect=records), self.assertRaises(ValueError):
                    transfer.verify_history(repo, [issue])


if __name__ == "__main__":
    unittest.main()

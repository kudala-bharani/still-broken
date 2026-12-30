"""Verify the post-hoc labels, denominators, and separation from issue text."""

from __future__ import annotations

import contextlib
from copy import deepcopy
from hashlib import sha256
import io
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from benchmarks import location_audit as audit


class LocationAuditTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = audit.location.load_results()
        cls.data = audit.load_results()

    def test_offline_checks_require_no_git_network_or_reranking(self):
        out = io.StringIO()
        with (
            patch.object(audit, "_git", side_effect=AssertionError("Git access")),
            patch.object(audit, "rank", side_effect=AssertionError("reranking")),
            patch("socket.create_connection", side_effect=AssertionError("network")),
            patch.object(sys, "argv", ["audit", "--check"]),
            contextlib.redirect_stdout(out),
        ):
            self.assertEqual(audit.main(), 0)
        self.assertIn("Post-hoc audit of 49 issues", out.getvalue())
        self.assertIn("7 function hits", out.getvalue())

    def test_distinct_file_function_and_unreachable_labels(self):
        result = self.data
        self.assertIs(result["post_hoc"], True)
        self.assertEqual(result["source_sha256"], audit.location.RESULTS_HASH)
        self.assertEqual(
            (result["n"], result["merges"], result["reachable"], result["missing"]), (49, 48, 18, 31)
        )
        expected = {
            "largest": (15, 28, None, None),
            "keyword": (28, 40, 4, 7),
            "dense": (18, 30, 1, 2),
            "hybrid": (23, 40, 2, 6),
        }
        for mode, scores in result["methods"].items():
            self.assertEqual(
                tuple(
                    scores[name] for name in ("file_top1", "file_top3", "function_top1", "function_top3")
                ),
                expected[mode],
            )
        self.assertEqual(result["single_file"]["n"], 36)
        self.assertEqual(
            result["single_file"]["top3"], {"largest": 19, "keyword": 28, "dense": 20, "hybrid": 28}
        )
        self.assertEqual(result["paired"], {"gains": 16, "losses": 4, "ties": 29})
        for row in result["rows"]:
            self.assertEqual(
                set(row), {"number", "commit", "parent", "changed", "unavailable", "representatives"}
            )
            self.assertNotIn("largest", row["representatives"])
        # A successful file match can have no eligible historical function.
        issue, record = self.base["rows"][0], result["rows"][0]
        self.assertTrue(set(issue["paths"]) & set(issue["predictions"]["keyword"][:3]))
        self.assertFalse(record["changed"])
        self.assertTrue(any(record["unavailable"].values()))

    def test_historical_labels_are_read_statically(self):
        old = audit._functions("""
raise RuntimeError("never execute this code")
class TestSample:
    async def test_flag(self):
        assert True
def test_same(): pass
def test_removed(): pass
def helper(): return False
""")
        after = audit._functions("""
class TestSample:
    async def test_flag(self):
        assert False
def test_same():
    # Formatting and line number change only.
    pass
def test_new():
    def test_inside(): pass
def helper(): return True
""")
        path = "tests/test_sample.py"
        address = path + "::TestSample::test_flag"
        changed, missing = audit._labels(path, old, after, {address})
        self.assertEqual(changed, [address])
        self.assertEqual(missing, [sha256((path + "::test_new").encode()).hexdigest()])
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            audit._functions("def test_a(): pass\ndef test_a(): pass")

    def test_inconsistent_positions_and_targets_are_rejected(self):
        for mutate in (
            lambda r: r["representatives"]["keyword"].reverse(),
            lambda r: r["changed"].append("tests/test_external.py::test_external"),
            lambda r: r["unavailable"].clear(),
            lambda r: r.update(number=0),
        ):
            rows = deepcopy(self.data["rows"])
            mutate(rows[0])
            with self.assertRaises(ValueError):
                audit.summarize(self.base, rows)
        rows = deepcopy(self.data["rows"])
        next(r for r in rows if r["number"] == 2897)["parent"] = "f" * 40
        with self.assertRaisesRegex(ValueError, "shared merge"):
            audit.summarize(self.base, rows)

    def test_optional_private_rerank_requires_matching_ids_and_hashes(self):
        rows = [
            {"number": row["number"], "title": "private", "body": "details"} for row in self.base["rows"]
        ]
        with patch.object(audit, "rank", side_effect=AssertionError("rerank on changed input")):
            for bad in (rows[:-1], rows + [rows[0]], rows, [dict(number=True, title="", body="")]):
                with self.assertRaises(ValueError):
                    audit.representatives(bad, self.base)
        title, body = "Hidden shell completion", "Includes hidden commands"
        digest = sha256((title + "\n\n" + body).encode()).hexdigest()
        result = audit.representatives(
            [dict(number=1, title=title, body=body)], {"rows": [dict(number=1, input_sha256=digest)]}
        )
        self.assertEqual(set(result[1]), {"keyword", "hybrid", "dense"})
        self.assertNotIn(body, json.dumps(result))

    def test_checkout_verifies_commit_and_first_parent_without_importing(self):
        old, merge, parent = "a" * 40, "b" * 40, "c" * 40
        path = "tests/test_sample.py"
        idx = SimpleNamespace(ref=old, docs=[SimpleNamespace(test=dict(path=path, name="test_example"))])
        issue = {"number": 7, "pr": 8, "commit": merge, "paths": [path]}

        def git(_checkout, command, *args):
            if command == "ls-tree":
                oid = {old: "1", parent: "2", merge: "3"}[args[1]]
                return f"100644 blob {oid * 40}\t{path}\0"
            self.assertEqual(command, "cat-file")
            if args == ("commit", merge):
                return f"parent {parent}\nparent {'d' * 40}\n\nAdd regression (#8)"
            key = args[1][0]
            self.assertIn(key, ("1", "2", "3"))
            return f"raise AssertionError('must not run')\ndef test_example(): assert {key}\n"

        with (
            tempfile.TemporaryDirectory() as folder,
            patch.object(audit, "_git", git),
            patch.object(audit, "index", return_value=idx),
        ):
            checkout = Path(folder)
            (checkout / ".git").mkdir()
            row = audit.checkout_labels(checkout, dict(rows=[issue]))[7]
            self.assertEqual(
                row, dict(parent=parent, changed=[path + "::test_example"], unavailable={path: []})
            )
            for mismatch in (dict(pr=90), dict(paths=[])):
                with self.assertRaises(ValueError):
                    audit.checkout_labels(checkout, dict(rows=[dict(issue, **mismatch)]))

    def test_drift_and_ordinary_folders_fail_closed(self):
        with tempfile.TemporaryDirectory() as folder:
            directory = Path(folder)
            with patch.object(audit, "_git", side_effect=AssertionError("outside checkout")):
                with self.assertRaisesRegex(ValueError, "checkout"):
                    audit.load_results(checkout=directory)
            changed = directory / "audit.json"
            changed.write_text(json.dumps({**self.data, "reachable": 49}), encoding="utf-8")
            with patch.object(audit, "ARCHIVE", changed):
                with self.assertRaisesRegex(ValueError, "archive"):
                    audit.load_results()


if __name__ == "__main__":
    unittest.main()

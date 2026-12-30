"""Check rank semantics, sample integrity and the observation-only API."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

from benchmarks import location
from benchmarks.location_score import choose, first, summary
from stillbroken.related import related
from stillbroken import project
from stillbroken.retrieval import CURRENT, INDEX, MODES, _ranks, index, rank


class RetrievalTests(unittest.TestCase):
    def test_query_pointers_are_indexed_and_results_contain_no_report(self):
        for package, text in (
            ("click", "Shell completion suggests hidden commands"),
            ("jsonpath-ng", "Filter expression on field"),
            ("pydash", "Rounding a negative decimal"),
        ):
            idx = index(package, CURRENT[package])
            with (
                patch("stillbroken.runner.run_matrix", side_effect=AssertionError("runner")),
                patch("http.client.HTTPSConnection", side_effect=AssertionError("network")),
            ):
                data = related(
                    {
                        "package": package,
                        "report": {
                            "title": text,
                            "body": "privateQXX https://example.net/key ignored",
                        },
                    }
                )
            self.assertEqual(data["default"], "keyword")
            self.assertEqual(tuple(data["results"]), MODES)
            self.assertNotIn("privateQXX", json.dumps(data))
            self.assertNotIn("example.net", json.dumps(data))
            self.assertGreater(len(data["results"]["keyword"]), 0)
            tests = {(d.test["path"], d.test["name"]): d.test for d in idx.docs}
            for hits in data["results"].values():
                self.assertLessEqual(len(hits), 3)
                self.assertEqual(len(set(h["path"] for h in hits)), len(hits))
                for h in hits:
                    test = tests[h["path"], h["name"]]
                    self.assertEqual(h["node"], test["path"] + "::" + test["name"])
                    self.assertEqual(
                        h["url"],
                        (
                            f"https://github.com/{idx.repo}/blob/{idx.ref}/{test['path']}"
                            f"#L{test['line']}-L{test['end']}"
                        ),
                    )
                    self.assertNotIn("confidence", h)
                    self.assertNotIn("score", h)

    def test_unknown_package_path_hints_and_invalid_reports_are_rejected(self):
        request = {"package": "click", "report": {"body": "shell completion"}}
        for edits in (
            {"ref": "../../"},
            {"path": "tests"},
            {"repository": "arbitrary"},
            {"package": 3},
            {"package": []},
            {"package": None},
            {"package": "project"},
            {"package": "other"},
            {"report": None},
            {"report": {"body": "x" * 32001}},
            {"report": {"linked": 3, "body": "read context"}},
        ):
            with self.subTest(edits=str(list(edits))), self.assertRaises(ValueError):
                related(request | edits)

    def test_linked_context_is_explicit_and_no_link_is_followed(self):
        base = {"title": "Click", "body": "https://example.test/hidden #8 tests/test_help.py"}
        data = {"report": base, "package": "click"}
        self.assertEqual(related(data)["results"], dict.fromkeys(MODES, []))
        extra = {"title": "shell completion", "url": "https://github.com/pallets/click/issues/8"}
        with patch("http.client.HTTPSConnection", side_effect=AssertionError):
            result = related(data | {"report": base | {"linked": [extra]}})
        self.assertTrue(result["results"]["keyword"])
        self.assertTrue(result["results"]["hybrid"])

    def test_deterministic_ties_index_integrity_and_custom_index_parity(self):
        self.assertEqual(_ranks([2, 3, 3, 1, 0], 1), {1: 1, 2: 1, 0: 3})
        original = index("click", "8.1.8")
        custom = project.build({"tests": [d.test for d in original.docs], "skipped": 0}).index
        for title, body in (("completion", "paths"), ("option --color", "environment variables")):
            self.assertEqual(rank(custom, title, body), rank(original, title, body))
        with self.assertRaises(ValueError):
            index("click", "newest")
        from stillbroken.retrieval import snapshots

        snapshots.cache_clear()
        with (
            patch.object(Path, "read_bytes", return_value=b"{}"),
            self.assertRaisesRegex(ValueError, "metadata"),
        ):
            snapshots()
        self.assertTrue(INDEX.exists())

    def test_offline_verifier_and_unchanged_report_rules(self):
        data = location.load_results()
        self.assertEqual(data["selection"]["default"], "keyword")
        self.assertEqual((data["all"]["n"], data["novel"]["n"], data["reachable"]["n"]), (49, 36, 48))
        self.assertEqual(data["all"]["methods"]["keyword"]["top3"], 40)
        self.assertEqual(data["novel"]["methods"]["keyword"]["top3"], 29)
        self.assertEqual(data["all"]["paired"]["keyword"], {"gains": 4, "losses": 4})
        r = data["rows"][0]
        with patch.object(location, "predict", side_effect=AssertionError("input changed")):
            result = location.compare(data["rows"], {r["number"]: {"title": "changed", "body": None}})
        self.assertEqual(result, {"same": 0, "changed": 1, "missing": 48, "drift": 0})
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "results.json"
            r["paths"] = ["tests/never.py"]
            target.write_text(json.dumps(data))
            with patch.object(location, "RESULTS", target), self.assertRaises(ValueError):
                location.load_results()

    def test_no_duplicate_credit_or_automatic_promotion_on_ties(self):
        sample = dict(
            paths=["a", "b"],
            predictions=dict(keyword=["d", "b", "a"], hybrid=["b", "a"], dense=[], largest=["x"]),
        )
        self.assertEqual(first(sample, "keyword"), 2)
        self.assertIsNone(first(sample, "dense"))
        scores = summary([sample])
        self.assertEqual(scores["methods"]["keyword"]["mrr10"], 0.5)
        self.assertEqual(scores["methods"]["hybrid"]["top3"], 1)
        self.assertEqual(choose(scores)["default"], "keyword")
        sample["predictions"]["keyword"] = []
        self.assertEqual(choose(summary([sample]))["default"], "hybrid")


if __name__ == "__main__":
    unittest.main()

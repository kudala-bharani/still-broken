"""Retain the standard study path and guard explicit historical comparisons."""

import sys
import unittest
from unittest.mock import patch

from stillbroken.lab import engine, pins, service, check
from stillbroken.lab.contract import encode
from stillbroken.runner._pins import wheel_dir

REPORT = {"report": {"repository": "Python-Markdown/markdown", "body": 'markdown.markdown("**sample**")'}}
SPEC = {"operation": "render", "source": "**sample**", "extensions": []}


class MarkdownHistory(unittest.TestCase):
    def test_archive_requires_an_explicit_choice(self):
        rows = service.plan(REPORT)["releases"]
        self.assertEqual(len(rows), 26)
        self.assertEqual([r for r in rows if not r.get("archive")], pins.release_info("markdown"))
        self.assertEqual(engine._selection("markdown", None), pins.release_info("markdown"))
        self.assertEqual(sum(bool(r.get("archive")) for r in rows), 10)
        self.assertEqual(
            [r["version"] for r in rows if r.get("python_311_only")],
            ["3.2.2", "3.3", "3.3.1", "3.3.3", "3.3.4"],
        )
        self.assertEqual(
            engine._selection("markdown", ["3.3.3"])[0]["compatible"], sys.version_info[:2] == (3, 11)
        )
        for package in ("click", "jsonpath-ng", "pydash", "python-dateutil"):
            self.assertEqual(pins.release_info(package), pins.release_info(package, include_archive=True))
        with self.assertRaisesRegex(ValueError, "distinct"):
            engine._selection("markdown", ["3.3.3", "3.3.3"])

    def test_legacy_discovery_never_runs_on_newer_python(self):
        with patch.object(sys, "version_info", (3, 12, 0)), patch.object(engine, "_invoke") as invoke:
            result = engine.run("markdown", SPEC, ["3.3.3"])
            invoke.assert_not_called()
        self.assertEqual(result["observed"], 0)
        self.assertIsNone(result["releases"][0]["result"])
        self.assertIn("Python", result["releases"][0]["error"])
        self.assertEqual(engine.inspect_receipt(result["receipt"])["package"], "markdown")
        with patch.object(sys, "version_info", (3, 11, 0)):
            self.assertFalse(pins._compatible("markdown", "3.3.1", ">=3.12"))
            self.assertFalse(pins._compatible("markdown", "3.3.1", "!=3.11.*,>=3.6"))

    def test_long_results_stay_importable_and_count_every_failure(self):
        # Near the per-worker limit, a full historical set can exceed the overall input bound.
        output = {"value": {"html": "a" * 8040}}
        versions = [r["version"] for r in pins.release_info("markdown", include_archive=True)]
        with (
            patch.object(engine, "_invoke", return_value=output),
            patch.object(sys, "version_info", (3, 11, 8)),
        ):
            result = engine.run("markdown", SPEC, versions)
        self.assertLessEqual(len(result["receipt"].encode()), 200_000)
        self.assertLess(len(encode({"receipt": result["receipt"], "confirmed": True})), 262144)
        self.assertGreater(result["observed"], 16)
        self.assertLess(result["observed"], 26)
        blob = engine.inspect_receipt(result["receipt"])
        self.assertEqual([r["version"] for r in blob["releases"]], versions)
        for r in result["releases"]:
            if r["error"]:
                self.assertIsNone(r["result"])
                self.assertIsNone(r["observation_id"])
                self.assertIsNone(r["exact_json"])
                self.assertIn("limit", r["error"])

    @unittest.skipUnless(wheel_dir().is_dir(), "Fetch wheels first.")
    def test_archive_controls_receipts_and_ci(self):
        draft = service.plan(REPORT)
        choices = [r["version"] for r in draft["releases"] if r.get("archive") and r["compatible"]]
        self.assertEqual(len(choices), 10 if sys.version_info[:2] == (3, 11) else 5)
        result = service.investigate(
            {**REPORT, "confirmed": True, "id": draft["candidates"][0]["id"], "versions": choices}
        )
        self.assertEqual(result["observed"], len(choices))
        self.assertEqual(result["distinct"], 1)
        self.assertEqual(result["releases"][0]["result"]["value"]["html"], "<p><strong>sample</strong></p>")
        self.assertTrue(engine.replay(result["receipt"])["comparison"]["matches"])
        self.assertEqual(check.check(result["receipt"], choices[0], ["3.11.5"])[0], check.MATCH)
        self.assertNotIn("decision", result)

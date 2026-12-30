"""Start from a verified report. No fixed answer or pre-approved work."""

from contextlib import redirect_stdout
from hashlib import sha256
from io import StringIO
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import start_report as start
from tests.test_prediction_replay import BASE, MERGE, REPO, write_tree
from workbench import service, showcase


class StartFromReport(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.cache = Path(tmp) / "replays"
        self.enterContext(patch.object(start.sources, "CACHE", self.cache))
        self.download = self.enterContext(
            patch.object(start.sources.archives, "download", side_effect=AssertionError)
        )
        self.fetch = self.enterContext(
            patch.object(start.intake, "fetch_issue", side_effect=AssertionError)
        )
        self.enterContext(patch.object(service.isolate, "available", return_value={"available": False}))
        self.enterContext(
            patch.object(service, "execute", side_effect=AssertionError("Never execute from the catalog"))
        )
        self.enterContext(
            patch.object(service, "inspect_receipt", side_effect=AssertionError("No saved receipts"))
        )
        self.pins = start.sources._Pins(REPO, BASE, MERGE)
        self.pair = [write_tree(self.pins.location(self.cache, REPO, r), r) for r in (BASE, MERGE)]
        self.report = {"title": "A wheel count is too low", "body": "I expected spin(2) to return 3."}
        self.case = {
            "case": "G02",
            "number": 12,
            "url": f"https://github.com/{REPO}/issues/12",
            "before_digest": self.pair[0].digest,
            "after_digest": self.pair[1].digest,
            "sha256": sha256(start.intake.report_text(self.report).encode()).hexdigest(),
        }

    def mock_catalog(self):
        self.enterContext(
            patch.object(start, "catalog", return_value={"G02": (self.case, self.pins, "c" * 64)})
        )

    def app(self):
        app = service.Service(service.open_project(), with_model=False)
        self.addCleanup(app.close)
        return app

    def test_complete_catalog_includes_unverified_examples_but_no_text(self):
        entries = start.options()
        self.assertEqual(
            [x["id"] for x in entries],
            [f"{letter}{i:02d}" for letter, (count, *_) in start.PINS.items() for i in range(1, count + 1)],
        )
        self.assertEqual(
            [x["id"] for x in entries if x["limited"] and x["id"][0] in "GHIJ"], ["I06", "J02"]
        )
        self.assertFalse(any(x["available"] for x in entries))
        for item in entries:
            self.assertEqual(set(item), {"id", "repo", "number", "title", "available", "limited"})
        for group, (n, case, record) in start.PINS.items():
            for change in ((n, case, "0" * 64), (n, "0" * 64, record), (n + 1, case, record)):
                with (
                    self.subTest(group=group),
                    patch.dict(start.PINS, {group: change}),
                    self.assertRaises(ValueError),
                ):
                    start.catalog()

    def test_source_limit_cannot_trigger_issue_or_archive_download(self):
        with self.assertRaisesRegex(ValueError, "source exceeded"):
            start.project_for("I06", fetch=True)
        self.fetch.assert_not_called()
        self.download.assert_not_called()

    def test_report_without_saved_answer_starts_empty(self):
        self.case["case"] = "H01"
        with patch.object(start, "catalog", return_value={"H01": (self.case, self.pins, None)}):
            start._store(self.case, self.report)
            app = self.app()
            session = app.dispatch({"op": "open_case", "case": "report-H01"})
            self.assertEqual(session["starting_issue"]["body"], self.report["body"])
            self.assertIsNone(session["starting_issue"]["reference"])
            self.assertIsNone(session["replay"])
            self.assertEqual(app._cases["report-H01"]._tickets, {})
            self.assertEqual(app.dispatch({"op": "activity"})["totals"]["submitted"], 0)

    def test_no_fetch_by_default_and_no_browser_paths(self):
        self.mock_catalog()
        app = self.app()
        with self.assertRaisesRegex(ValueError, "not cached"):
            start.project_for("G02")
        for key in ("report-G02", "report-G01", "report-g02", "report-G17", "report-G1", "report-../G02"):
            with self.assertRaises(ValueError):
                app.dispatch(dict(op="open_case", case=key))
        for field in ("fetch", "report", "path", "approved"):
            with self.assertRaisesRegex(ValueError, "Unexpected fields"):
                app.dispatch({"op": "open_case", "case": "report-G02", field: True})
        self.assertEqual(app._cases, {})
        self.fetch.assert_not_called()

    def test_unedited_report_without_model_answer(self):
        self.mock_catalog()
        start._store(self.case, self.report)
        app = self.app()
        before = app.info()
        self.assertTrue(app.dispatch({"op": "reports"})[0]["available"])
        session = app.dispatch({"op": "open_case", "case": "report-G02"})
        self.assertEqual(
            session["starting_issue"],
            dict(id="G02", reference="c" * 64, url=self.case["url"], **self.report),
        )
        self.assertIsNone(session["replay"])
        self.assertEqual(session["examples"], [])
        self.assertNotIn("starting_issue", before)
        self.assertNotIn(self.report["title"], json.dumps(app.info()))
        self.assertEqual(app._cases["report-G02"]._tickets, {})
        self.assertEqual(app.dispatch(dict(op="activity"))["totals"]["submitted"], 0)
        with self.assertRaisesRegex(ValueError, showcase.UNKNOWN):
            app.dispatch({"op": "reports", "scope": "report-G02"})
        self.assertEqual(app.info(), before)
        self.fetch.assert_not_called()

    def test_explicit_fetch_only_once_and_store_only_public_text(self):
        self.mock_catalog()
        self.fetch.side_effect = None
        self.fetch.return_value = dict(self.report, url=self.case["url"], other="unneeded")
        out = StringIO()
        with redirect_stdout(out):
            self.assertEqual(start.main(["G02", "--fetch"]), 0)
            self.assertEqual(start.main(["G02", "--fetch"]), 0)
        self.assertNotIn(self.report["body"], out.getvalue())
        self.fetch.assert_called_once_with(self.case["url"])
        self.assertEqual(json.loads(start._path("G02").read_bytes()), self.report)
        self.download.assert_not_called()

    def test_changed_public_report_does_not_replace_an_expected_input(self):
        self.mock_catalog()
        self.fetch.side_effect = None
        self.fetch.return_value = dict(self.report, url=self.case["url"], body="new text")
        with self.assertRaisesRegex(ValueError, "differs"):
            start.project_for("G02", fetch=True)
        self.assertFalse(start._path("G02").exists())
        start._store(self.case, self.report)
        path = start._path("G02")
        for changes in (
            {"expected": "3"},
            {"title": "edited"},
            {"body": "I expected spin(2) to return 4."},
        ):
            text = json.dumps(dict(self.report, **changes))
            path.write_text(text)
            with self.assertRaises(ValueError):
                start.project_for("G02", fetch=True)
            self.assertEqual(path.read_text(), text)
        self.assertEqual(self.fetch.call_count, 1)

    def test_changed_source_and_incompatible_cache_rejected_on_every_open(self):
        self.mock_catalog()
        start._store(self.case, self.report)
        app = self.app()
        app.dispatch({"op": "open_case", "case": "report-G02"})
        target = self.pins.location(self.cache, REPO, MERGE) / "loom.py"
        target.write_text("def spin(v): return v*2")
        with self.assertRaisesRegex(ValueError, showcase.UNAVAILABLE):
            app.dispatch({"op": "open_case", "case": "report-G02"})
        self.assertEqual(app._cases["report-G02"].project.target.digest, self.pair[1].digest)

    def test_duplicate_keys_and_links_are_rejected(self):
        self.mock_catalog()
        start._store(self.case, self.report)
        path = start._path("G02")
        raw = path.read_text()
        path.write_text('{"body":"first",' + raw[1:])
        with self.assertRaises(ValueError):
            start.project_for("G02")
        path.write_text(raw)
        outside = self.cache.parent / "other.json"
        os.link(path, outside)
        with self.assertRaises(ValueError):
            start.project_for("G02")
        path.unlink()
        path.symlink_to(outside)
        with self.assertRaises(ValueError):
            start.project_for("G02")

    def test_cached_lookup_does_not_trigger_public_request_after_source_mismatch(self):
        self.mock_catalog()
        self.case["after_digest"] = "f" * 64
        with self.assertRaisesRegex(ValueError, "Cached source"):
            start.project_for("G02", fetch=True)
        self.fetch.assert_not_called()

"""Reconstructing the paired trial must fail closed on input drift."""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

from benchmarks.repository import restore, trial
from benchmarks.repository.sampling import screen


class TestRestore(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.issue = {"repo": "org/tool", "number": 5, "created_at": "2000-01-01T00:00:01Z"}
        self.row = {**self.issue, "title": "An example", "body": "A test."}
        meta = {
            **self.issue,
            "sha256": screen.fingerprint(self.row["title"], self.row["body"]),
            "skip": False,
        }
        patch = mock.patch.object(
            trial, "metadata", return_value=[("A01", meta), ("A02", dict(meta, number=6, skip=True))]
        )
        patch.start()
        self.addCleanup(patch.stop)
        self.raw = dict(self.row, html_url="https://github.com/ORG/Tool/issues/5", user={"x": "private"})
        self.raw.pop("repo")

    def test_strip_extras_convert_github_format_and_load_offline(self):
        src = self.root / "input.json"
        trial.save(src, [self.raw])
        with mock.patch.object(restore, "fetch", side_effect=AssertionError):
            self.assertEqual(restore.recover(self.root, src), 1)
            self.assertEqual(restore.recover(self.root), 1)
        self.assertEqual(trial.get(self.root / "reports.json"), [self.row])

    def test_cache_survives_and_never_requests_withheld(self):
        with mock.patch.object(restore, "fetch", return_value=self.raw) as call:
            self.assertEqual(restore.recover(self.root, online=True), 1)
            (self.root / "reports.json").unlink()
            self.assertEqual(restore.recover(self.root, online=True), 1)
            self.assertEqual(call.call_count, 1)
            self.assertEqual(call.call_args.args[0]["number"], 5)
        self.assertEqual(trial.get(self.root / "downloads/A01.json"), self.row)

    def test_redirect_drift_pr_and_contamination_block_writes(self):
        with self.assertRaises(ValueError):
            restore.NoRedirect().redirect_request()
        for raw in (
            dict(self.raw, body="different"),
            dict(self.raw, pull_request={}),
            dict(self.raw, number=6),
            dict(self.raw, html_url="https://example.org"),
        ):
            with mock.patch.object(restore, "fetch", return_value=raw), self.assertRaises(ValueError):
                restore.recover(self.root, online=True)
            self.assertFalse((self.root / "downloads/A01.json").exists())
        src = self.root / "input.json"
        trial.save(src, [self.row, dict(self.row, number=6)])
        with self.assertRaises(ValueError):
            restore.recover(self.root, src)
        self.assertFalse((self.root / "reports.json").exists())

    def test_after_requires_sealed_predictions(self):
        with (
            mock.patch.object(trial, "verify", return_value={}),
            mock.patch.object(restore.snapshots, "download", side_effect=AssertionError),
            self.assertRaises(FileNotFoundError),
        ):
            restore.sources(self.root, merges=True, online=True)

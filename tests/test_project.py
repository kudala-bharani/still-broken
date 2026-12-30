"""Opt-in local search should work with inert, private and imperfect checkouts."""

from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
from unittest import TestCase
from unittest.mock import patch

from stillbroken import project
from stillbroken.related import related


class ProjectTests(TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.root = self.tmp / "private folder"
        self.root.mkdir()
        self.sample = self.root / "tests" / "test_receipts.py"
        self.sample.parent.mkdir()
        self.sample.write_text(
            "from inaccessible import calculate_tax as estimate\n"
            'raise RuntimeError("do not import this suite")\n'
            "def test_charging_a_card():\n"
            '    """Never expose secret_literal"""\n'
            '    return estimate("secret_literal")\n',
            encoding="utf-8",
        )

    def test_identifiers_only_no_import_no_links_no_access_after_startup(self):
        original = project.load_project(self.root)
        self.assertEqual(original.info(), {"tests": 1, "files": 1, "skipped": 0})
        self.assertNotIn("secret_literal", str(original))
        self.assertNotIn("private folder", str(original))
        self.assertNotIn("RuntimeError", str(original))
        self.sample.unlink()
        with patch.object(project, "load_project", side_effect=AssertionError("must not rescan")):
            data = related(
                {"package": "project", "report": {"body": "calculate tax secret_body"}}, project=original
            )
        self.assertNotIn("secret", json.dumps(data))
        self.assertEqual(data["repository"], "")
        hit = data["results"]["keyword"][0]
        self.assertIsNone(hit["url"])
        self.assertEqual(hit["line"], 3)
        self.assertEqual(hit["end"], 5)
        self.assertEqual(hit["node"], "tests/test_receipts.py::test_charging_a_card")
        self.assertIn("tax", hit["matches"])

    def test_skips_symlinks_ignored_trees_fifos_and_ambiguous_modules(self):
        outside = self.tmp / "other"
        outside.mkdir()
        text = "def test_other(): pass\n"
        for folder in [
            outside,
            *(self.root / p for p in (".venv", "node_modules", ".git", "vendor", "build")),
        ]:
            folder.mkdir(exist_ok=True)
            (folder / "test_excluded.py").write_text(text)
        (self.root / "test_link.py").symlink_to(outside / "test_excluded.py")
        (self.root / "link").symlink_to(outside, target_is_directory=True)
        os.mkfifo(self.root / "test_pipe.py")
        (self.root / "test_big.py").write_bytes(b" " * (project.MAX_FILE_BYTES + 1))
        (self.root / "test_bad.py").write_bytes(b"\xff")
        (self.root / "test_invalid.py").write_bytes(b"bad syntax")
        (self.root / "test_repeat.py").write_text(text + text)
        (self.root / "helpers.py").write_text(text)
        (self.root / "invoice_test.py").write_text(
            "class TestInvoices:\n async def test_async_payment(self):pass"
        )
        result = project.load_project(self.root)
        self.assertEqual(result.info(), {"files": 2, "tests": 2, "skipped": 4})
        self.assertEqual(result.index.docs[0].test["name"], "TestInvoices::test_async_payment")

    def test_changed_source_requires_an_explicit_rebuild(self):
        before = project.extract(self.root)
        self.sample.write_text("def test_discount():pass")
        after = project.extract(self.root)
        self.assertNotEqual(project.build(after).index.ref, project.build(before).index.ref)
        self.assertEqual(project.build(after).index.ref, project.load_project(self.root).index.ref)

    def test_refuses_empty_and_large_workspaces(self):
        for setting in ("MAX_FILES", "MAX_TOTAL", "MAX_DEFINITIONS", "MAX_NODES"):
            with patch.object(project, setting, 0), self.assertRaises(ValueError):
                project.extract(self.root)
        for folder in (Path("/"), Path.home(), self.sample):
            with self.assertRaises(ValueError):
                project.extract(folder)
        self.sample.unlink()
        with self.assertRaisesRegex(ValueError, "No supported tests"):
            project.load_project(self.root)

    def test_timeout_has_no_internal_trace_or_report(self):
        with (
            patch.object(
                project.subprocess, "run", side_effect=project.subprocess.TimeoutExpired("private", 1)
            ),
            self.assertRaisesRegex(ValueError, "timed out"),
        ):
            project.load_project(self.root)

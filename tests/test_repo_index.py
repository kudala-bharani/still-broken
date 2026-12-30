"""Contract tests for local checkout indexing. All repositories are synthetic."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import tempfile
from textwrap import dedent
import unittest
from unittest.mock import patch

from workbench import index


@unittest.skipUnless(hasattr(os, "O_NOFOLLOW") and os.scandir in os.supports_fd, "Requires POSIX dir_fd")
class RepositoryIndexTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="stillbroken-index-")
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name) / "checkout"
        self.root.mkdir()

    def write(self, path, contents):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(contents, bytes):
            target.write_bytes(contents)
        else:
            target.write_text(dedent(contents).lstrip("\n"), encoding="utf-8")
        return target

    def test_sources_are_frozen_and_only_display_paths_are_readable(self):
        data = b"\xef\xbb\xbfdef parse(a=0):\r\n    return a\r\n"
        source = self.write("src/pkg/api.py", data)
        self.write("src/pkg/__init__.py", "from .api import parse\n")
        self.write("tests/test_read.py", "def test_read(): pass\n")
        self.write("tests/helpers.py", "def helper(): pass\n")
        snapshot = index.scan(self.root)
        self.assertEqual(set(snapshot.files), {"pkg/api.py", "pkg/__init__.py"})
        self.assertEqual(snapshot.files["pkg/api.py"], data)
        self.assertEqual(snapshot.source("src/pkg/api.py", 0, 1), "def parse(a=0):")
        self.assertEqual(snapshot.source("tests/test_read.py", 1, 1), "def test_read(): pass")
        for bad in (str(source), "pkg/api.py", "../src/pkg/api.py", "", None):
            self.assertEqual(snapshot.source(bad, 1, 2), "")
        source.unlink()
        self.assertEqual(snapshot.source("src/pkg/api.py", 2, 2), "    return a")
        self.assertEqual(snapshot.files["pkg/api.py"], data)
        with self.assertRaises(TypeError):
            snapshot.files["pkg/api.py"] = b""
        snapshot.symbols[0]["params"][0]["name"] = "bad"
        snapshot.search("parse")["symbols"][0]["aliases"].clear()
        snapshot.info()["skipped"]["bogus"] = 4
        self.assertEqual(snapshot.symbols[0]["params"][0]["name"], "a")
        self.assertEqual(snapshot.symbols[0]["aliases"], ["pkg.parse"])
        self.assertEqual(snapshot.info()["skipped"], {})
        self.assertEqual(snapshot.info()["test_files"], 2)
        self.assertEqual(snapshot.info()["tests"], 1)
        self.assertNotIn(str(self.root), json.dumps(snapshot.info()))
        json.dumps(snapshot.symbols)
        json.dumps(snapshot.search("parse"))

    def test_relocation_and_excluded_files_do_not_change_the_digest(self):
        self.write("src/reader.py", "def read(): pass")
        self.write("tests/test_reader.py", "def test_read(): pass")
        original = index.scan(self.root).digest
        self.assertRegex(original, r"^[0-9a-f]{64}$")
        self.write("docs/example.py", "def read(): return 1")
        self.root = self.root.rename(self.root.parent / "renamed")
        self.assertEqual(original, index.scan(self.root).digest)
        self.write("tests/test_reader.py", "def test_read(): return 2")
        changed = index.scan(self.root).digest
        self.assertNotEqual(changed, original)
        self.write("src/reader.py", "def read(): return 2")
        self.assertNotEqual(changed, index.scan(self.root).digest)

    def test_single_module_package_namespace_and_monorepo_source_roots(self):
        for path in (
            "solo.py",
            "src/alpha/main.py",
            "lib/beta/core.py",
            "src/main/python/gamma/utils.py",
            "packages/toy-module/src/toy/api.py",
            "regular/__init__.py",
            "regular/src/thing.py",
        ):
            self.write(path, "def execute(): pass")
        self.write("setup.py", "raise SystemExit")
        self.write("src/bad.file.py", "def execute(): pass")
        self.write("src/foo-bar.py", "def execute(): pass")
        snapshot = index.scan(self.root)
        self.assertEqual(
            {row["module"] for row in snapshot.symbols},
            {"solo", "alpha.main", "beta.core", "gamma.utils", "toy.api", "regular", "regular.src.thing"},
        )
        self.assertEqual(snapshot.info()["skipped"]["invalid_module"], 2)
        self.assertEqual(snapshot.info()["skipped"]["excluded_script"], 1)
        package = index.scan(self.root / "regular")
        self.assertEqual(set(package.files), {"regular/__init__.py", "regular/src/thing.py"})
        self.assertEqual({s["module"] for s in package.symbols}, {"regular", "regular.src.thing"})

    def test_duplicate_normalization_is_visible(self):
        self.write("src/codec/reader.py", "def preferred(): pass")
        self.write("codec/reader.py", "def shadow(): pass")
        self.write("CODEC/Reader.py", "def another_shadow(): pass")
        snapshot = index.scan(self.root)
        self.assertEqual(snapshot.files, {"codec/reader.py": b"def preferred(): pass"})
        self.assertGreaterEqual(snapshot.info()["skipped"]["duplicate_module"], 1)

    def test_source_never_runs_and_worker_never_imports_from_checkout(self):
        marker = self.root.parent / "triggered"
        dangerous = f"from pathlib import Path\nPath({str(marker)!r}).touch()\n"
        for path in ("sitecustomize.py", "ast.py", "json.py", "src/api.py", "tests/test_api.py"):
            self.write(path, dangerous + "def read(a=touch()): pass\n")
        snapshot = index.scan(self.root)
        snapshot.search(dangerous)
        self.assertFalse(marker.exists())
        self.assertNotIn("sitecustomize.py", snapshot.files)
        row = next(row for row in snapshot.symbols if row["module"] == "api")
        self.assertEqual(row["params"][0]["default"], "touch()")
        self.assertFalse(row["params"][0]["required"])

    def test_hidden_vendor_generated_fixture_and_secret_exclusions(self):
        for path in (
            ".git/hooks/run.py",
            ".env/local.py",
            "vendor/lib.py",
            "pkg/_vendor/copy.py",
            "venv/bin/a.py",
            "node_modules/pkg/index.py",
            "tests/fixtures/project/lib.py",
            "dist/wheel/lib.py",
            "__pycache__/copy.py",
            "credentials.py",
            "local_settings.py",
            "service-account.py",
            "settings/secrets_prod.py",
            "private_keys/example.py",
            "conftest.py",
            "testing/data.py",
        ):
            self.write(path, "def unsafe(): pass")
        self.write("config.py", 'CONFIG = {"client_secret": "dummy_private_field"}')
        self.write("fixture.py", 'key = "-----BEGIN RSA PRIVATE KEY-----"')
        self.write("good.py", "def okay(): pass")
        snapshot = index.scan(self.root)
        self.assertEqual(set(snapshot.files), {"good.py"})
        self.assertEqual(snapshot.info()["skipped"]["sensitive_content"], 2)
        self.assertGreaterEqual(snapshot.info()["skipped"]["sensitive_path"], 5)
        self.assertEqual(snapshot.source("tests/fixtures/project/lib.py", 1, 1), "")
        self.assertFalse(snapshot.info()["truncated"])

    def test_links_fifo_and_path_traversal_are_rejected(self):
        outside = self.root.parent / "external"
        outside.mkdir()
        file = outside / "outside.py"
        file.write_text("def private(): pass")
        (self.root / "dir").symlink_to(outside, target_is_directory=True)
        (self.root / "symlink.py").symlink_to(file)
        os.link(file, self.root / "hardlink.py")
        os.mkfifo(self.root / "pipe.py")
        snapshot = index.scan(self.root)
        self.assertFalse(snapshot.files)
        self.assertEqual(snapshot.info()["skipped"]["symlink"], 2)
        self.assertEqual(snapshot.info()["skipped"]["non_regular"], 2)
        with self.assertRaises(ValueError):
            index.scan(self.root / "dir")
        with self.assertRaises(ValueError):
            index.scan(Path.home())
        with self.assertRaises(ValueError):
            index.scan(Path("/"))
        with self.assertRaises(ValueError):
            index.scan(self.root / "missing")

    def test_directory_swap_during_scan_cannot_redirect_to_another_tree(self):
        self.write("src/target.py", "def original(): pass")
        outside = self.root.parent / "outside"
        outside.mkdir()
        (outside / "target.py").write_text("def redirected(): pass")
        read = index._read

        def swap(*args):
            (self.root / "src").rename(self.root / "before")
            (self.root / "src").symlink_to(outside, target_is_directory=True)
            return read(*args)

        with patch.object(index, "_read", side_effect=swap):
            snapshot = index.scan(self.root)
        self.assertFalse(snapshot.files)
        self.assertEqual(snapshot.info()["skipped"]["io"], 1)

    def test_bad_encodings_and_malformed_or_overly_complex_source_are_isolated(self):
        self.write("a.py", b"# coding: latin-1\ntext = 1")
        self.write("b.py", b"\xff\xfe")
        self.write("c.py", "def broken(:\n")
        self.write("d.py", "numbers = [" + "1," * 81_000 + "]")
        self.write("e.py", "def good(): return 'é'")
        snapshot = index.scan(self.root)
        self.assertEqual(set(snapshot.files), {"e.py"})
        self.assertEqual(snapshot.info()["skipped"], {"encoding": 2, "syntax": 1, "complexity": 1})
        self.assertTrue(snapshot.info()["truncated"])

    def test_scan_and_display_limits(self):
        self.write("source.py", "x = 1\n" * 120)
        self.write("wide.py", "# " + "界" * 7_000)
        self.write("too_big.py", "x" * (index.MAX_FILE_BYTES + 1))
        self.write("tests/test_many.py", "def test_many(): pass")
        snapshot = index.scan(self.root)
        self.assertEqual(len(snapshot.source("source.py", -1, 1000).splitlines()), index.MAX_LINES)
        self.assertLessEqual(len(snapshot.source("wide.py", 1, 1).encode()), index.MAX_SNIPPET_BYTES)
        self.assertEqual(snapshot.source("source.py", 5, 2), "")
        self.assertEqual(snapshot.source("source.py", 0, "bad"), "")
        self.assertTrue(snapshot.info()["truncated"])
        self.assertEqual(snapshot.info()["skipped"]["file_bytes"], 1)
        with patch.object(index, "MAX_FILES", 2):
            limited = index.scan(self.root)
            self.assertEqual(limited.info()["skipped"]["files"], 1)
            self.assertEqual(limited.info()["test_files"], 0)
        with patch.object(index, "MAX_BYTES", 800):
            self.assertEqual(index.scan(self.root).info()["skipped"]["total_bytes"], 1)
        with patch.object(index, "MAX_ENTRIES", 2):
            self.assertEqual(index.scan(self.root).info()["skipped"]["entries"], 1)
        with patch.object(index, "MAX_DEPTH", 0):
            self.assertEqual(index.scan(self.root).info()["skipped"]["depth"], 1)

    def test_parser_timeout_fails_closed(self):
        self.write("lib.py", "def read(): pass")
        with patch.object(index.subprocess, "run", side_effect=subprocess.TimeoutExpired("worker", 18)):
            with self.assertRaisesRegex(ValueError, "Source parsing failed"):
                index.scan(self.root)

    def test_empty_project_and_empty_queries(self):
        snapshot = index.scan(self.root)
        self.assertEqual(snapshot.symbols, ())
        self.assertEqual(snapshot.search("what"), {"symbols": [], "tests": []})
        self.write("api.py", "def read(): pass")
        snapshot = index.scan(self.root)
        for text, limit in (("", 8), (" ", 8), ("read", 0), ("read", -1), ("read", True), (None, 8)):
            self.assertEqual(snapshot.search(text, limit), {"symbols": [], "tests": []})

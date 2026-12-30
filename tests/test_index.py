"""Offline checks for the packaged upstream test metadata and its static extractor."""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import sys
import tarfile
import unittest
from unittest.mock import patch

from scripts import index_tests as index


class IndexTests(unittest.TestCase):
    def test_offline_verification_detects_edits_and_never_fetches(self):
        with (
            patch.object(index, "fetch", side_effect=AssertionError("unexpected network access")),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            for args in ([], ["--check"]):
                with patch.object(sys, "argv", ["index_tests.py", *args]):
                    self.assertEqual(index.main(), 0)
        data, notices = index.INDEX.read_bytes(), index.NOTICES.read_bytes()
        for pair in ((data[:-1], notices), (data, notices[:-1])):
            with self.assertRaises(ValueError):
                index.verify(*pair)

    def test_release_inventory_and_identifier_only_schema(self):
        content = json.loads(index.INDEX.read_bytes())
        notices = index.NOTICES.read_text(encoding="utf-8")
        self.assertEqual(set(content), {"schema", "snapshots"})
        self.assertEqual(content["schema"], 1)
        expected = {
            ("click", "8.5.1"): (566, 43),
            ("click", "8.1.8"): (321, 20),
            ("pydash", "8.1.0"): (410, 10),
            ("jsonpath-ng", "1.18.0"): (326, 35),
        }
        for pin, snapshot in zip(index.RELEASES, content["snapshots"], strict=True):
            tests = snapshot.pop("tests")
            self.assertEqual(
                snapshot,
                dict(
                    package=pin.package,
                    repo=pin.repo,
                    version=pin.version,
                    ref=pin.ref,
                    source_url=pin.url,
                    sha256=pin.sha256,
                ),
            )
            self.assertRegex(pin.ref, r"^[0-9a-f]{40}$")
            self.assertIn(f"https://github.com/{pin.repo}/tree/{pin.ref}", notices)
            self.assertEqual(
                (len(tests), len({row["path"] for row in tests})),
                expected.pop((pin.package, pin.version)),
            )
            self.assertEqual(len({(row["path"], row["name"]) for row in tests}), len(tests))
            self.assertEqual(tests, sorted(tests, key=lambda row: (row["path"], row["line"])))
            for row in tests:
                self.assertEqual(set(row), {"path", "name", "line", "end", "calls", "terms"})
                self.assertTrue(index.TEST_PATH.fullmatch(row["path"]))
                self.assertFalse(row["path"].startswith(index.EXCLUDED))
                self.assertTrue(0 < row["line"] <= row["end"])
                self.assertTrue(row["name"].split("::")[-1].startswith("test"))
                self.assertTrue(row["calls"] or row["terms"])
                self.assertTrue(set(row["calls"]).isdisjoint(row["terms"]))
                for field in ("calls", "terms"):
                    self.assertEqual(row[field], sorted(set(row[field])))
                for name in (*row["name"].split("::"), *row["calls"], *row["terms"]):
                    self.assertTrue(name.isidentifier())
        self.assertFalse(expected)
        self.assertEqual(notices.count("Copyright 2014 Pallets"), 1)
        self.assertIn("Copyright (c) 2020 Derrick Gilland", notices)
        self.assertIn("Apache License", notices)

    def test_named_tables_aliases_and_keywords_without_literals_or_execution(self):
        source = b"""
import click as api
import pytest
from click import Choice as Pick
from pathlib import Path
raise AssertionError("never execute")
variants = pytest.mark.parametrize("private_value", [Pick(["not_a_term"])])
@variants
def test_settings(fixture_data):
    '''issue 98765 and private_comment'''
    # sensitive_identifier
    Path("private_path")
    api.option("--private-flag", is_flag=True, default=fixture_data)
"""
        (row,) = index.definitions(source, "tests/test_demo.py", "click")
        self.assertEqual(row["calls"], ["option"])
        self.assertEqual(row["terms"], ["Choice", "default", "fixture_data", "is_flag", "variants"])
        self.assertEqual((row["line"], row["end"]), (9, 13))

    def test_node_names_and_exclusion_of_non_test_helpers(self):
        source = b"""
from pytest import fixture as setup
from unittest import TestCase
import pydash as _
class TestContainer:
    async def test_join(self):
        def test_inner():
            return _.join([])
        test_inner()
class EmbeddedCase(TestCase):
    def test_join(self):
        _.join([])
class Example:
    def test_ignored(self): pass
class TestHelper:
    __test__ = False
    def test_disabled(self): pass
class TestWithConstructor:
    def __init__(self): pass
    def test_uncollectable(self): pass
@setup()
def test_fixture(): pass
"""
        rows = index.definitions(source, "tests/test_demo.py", "pydash")
        self.assertEqual([r["name"] for r in rows], ["TestContainer::test_join", "EmbeddedCase::test_join"])
        self.assertIn("TestContainer", rows[0]["terms"])
        self.assertTrue(all("join" in row["calls"] for row in rows))

    def test_archive_authentication_precedes_parsing_and_checks_commit(self):
        pin = index.RELEASES[0]
        with patch.object(tarfile, "open", side_effect=AssertionError("unexpected decompression")):
            with self.assertRaisesRegex(ValueError, "digest"):
                index.snapshot(pin, b"untrusted bytes")
        stream = io.BytesIO()
        with tarfile.open(fileobj=stream, mode="w:gz", pax_headers={"comment": "wrong commit"}) as tar:
            tar.addfile(tarfile.TarInfo("sample.txt"))
        archive = stream.getvalue()
        with self.assertRaisesRegex(ValueError, "commit"):
            index.snapshot(pin._replace(sha256=hashlib.sha256(archive).hexdigest()), archive)

    def test_in_memory_build_honors_paths_and_does_not_follow_links(self):
        pin = index.RELEASES[0]
        stream = io.BytesIO()
        prefix = f"{pin.package}-{pin.version}/"
        sample = b"def test_render(): render()"
        files = {
            pin.license_file: b"Sample license",
            "tests/sub/render_test.py": sample,
            "tests/test_module.py": sample,
            "tests/helpers.py": sample,
            "tests/../test_traversal.py": sample,
            "tests/benchmarks/test_benchmark.py": sample,
        }
        with tarfile.open(fileobj=stream, mode="w:gz", pax_headers={"comment": pin.ref}) as tar:
            for path, data in files.items():
                member = tarfile.TarInfo(prefix + path)
                member.size = len(data)
                tar.addfile(member, io.BytesIO(data))
            link = tarfile.TarInfo(prefix + "tests/test_link.py")
            link.type = tarfile.SYMTYPE
            link.linkname = "test_module.py"
            tar.addfile(link)
        archive = stream.getvalue()
        snapshot, notice = index.snapshot(pin._replace(sha256=hashlib.sha256(archive).hexdigest()), archive)
        self.assertEqual(notice, "Sample license")
        self.assertEqual(
            [r["path"] for r in snapshot["tests"]],
            ["tests/sub/render_test.py", "tests/test_module.py"],
        )


if __name__ == "__main__":
    unittest.main()

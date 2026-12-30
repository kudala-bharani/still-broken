"""Exercise the opt-in table path using temporary, generated packages only."""

from dataclasses import replace
import hashlib
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from workbench import index, isolate, literal_tables, probe_worker


def padded(source=b"values = {1: 'one'}", size=index.MAX_FILE_BYTES + 1):
    return (source + b"\n#").ljust(size, b" ")


class LiteralTables(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.package = self.root / "src/loom"
        self.package.mkdir(parents=True)
        (self.package / "__init__.py").write_bytes(b"def label(x): return x\n")
        (self.root / "test_label.py").write_bytes(b"def test_label(): pass\n")
        self.paths = ("src/loom/alpha.py", "src/loom/beta.py", "src/loom/gamma.py")
        for path in self.paths:
            (self.root / path).write_bytes(padded())
        self.file = self.root / self.paths[0]
        self.source = index.scan(self.root)

    def prepare(self, paths=None):
        return literal_tables.prepare(self.source, self.root, self.paths[:1] if paths is None else paths)

    def test_large_utf8_tables_are_frozen_without_host_parsing_or_indexing(self):
        phrases = (
            '\ufeff# coding: utf-8\r\n"""Generated words."""\r\n'
            "from __future__ import unicode_literals\r\nphrases = {\r\n"
            + "".join(f'  "阿Ｑ{n}": [["ā"], ["Ｑ"]],\r\n' for n in range(57_000))
            + "}\r\n"
        ).encode()
        numbers = ("values = {" + "".join(f'{n}: "字", ' for n in range(72_000)) + "}").encode()
        self.file.write_bytes(phrases)
        (self.root / self.paths[1]).write_bytes(numbers)
        with (
            patch("ast.parse", side_effect=AssertionError("No host AST")),
            patch.object(isolate, "run", side_effect=AssertionError("No probes")),
            patch("importlib.import_module", side_effect=AssertionError("No checkout import")),
        ):
            layer = self.prepare(self.paths[1::-1])
        snap = layer.snapshot
        info = layer.info()
        self.assertTrue(info["caveated"])
        self.assertEqual(info["mode"], "literal_tables")
        self.assertEqual(info["original_digest"], self.source.digest)
        self.assertEqual(info["digest"], snap.digest)
        self.assertNotEqual(snap.digest, self.source.digest)
        self.assertEqual(info["added"], ["loom/alpha.py", "loom/beta.py"])
        self.assertTrue(info["diagnostics"])
        self.assertEqual(
            info["tables"],
            [
                {"path": path, "sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw)}
                for path, raw in zip(self.paths[:2], (phrases, numbers), strict=True)
            ],
        )
        self.assertEqual(dict(layer.tables), {"loom/alpha.py": phrases, "loom/beta.py": numbers})
        with self.assertRaises(TypeError):
            layer.tables["loom/alpha.py"] = b""
        self.assertIs(snap.files, self.source.files)
        self.assertEqual(snap.symbols, self.source.symbols)
        self.assertEqual(snap.search("label"), self.source.search("label"))
        self.assertFalse(snap.source(self.paths[0], 1, 2))
        self.assertNotIn("literal_tables", self.source.info())
        self.assertNotIn(str(self.root), json.dumps(info))
        self.assertNotIn("阿Ｑ", repr(layer))
        info["tables"].clear()
        self.assertEqual(len(layer.info()["tables"]), 2)

    def test_package_roots_nested_packages_and_three_tables(self):
        layer = self.prepare(self.paths)
        self.assertEqual(len(layer.tables), 3)
        self.assertEqual(layer.snapshot.digest, self.prepare(self.paths[::-1]).snapshot.digest)
        nested = self.package / "words"
        nested.mkdir()
        (nested / "__init__.py").touch()
        (nested / "dictionary.py").write_bytes(padded(b"lexicon={0xAB: [1, [2, ['word',],],],}"))
        package = index.scan(self.package)
        result = literal_tables.prepare(package, self.package, ("words/dictionary.py",))
        self.assertEqual(list(result.tables), ["loom/words/dictionary.py"])

    def test_only_one_plain_literal_dictionary(self):
        cases = (
            b"data = make_table()",
            b"data: dict = {1: 2}",
            b"first = second = {}",
            b"pkg.data = {}",
            b"__builtins__ = {}",
            b"values = {key: 'name'}",
            b"values = {'name': other}",
            b"values = {1: abs(2)}",
            b"values = {1: f'{2}'}",
            b"values = {True: 1}",
            b"values = {2: 1.5}",
            b"values = {2: b'bytes'}",
            b"values = {1: {2: 3}}",
            b"values = {1: (2, 3)}",
            b"values = {1: [[[[[2]]]]]}",
            b"values = {**mapping}",
            b"values = {1: [n for n in names]}",
            b"values = {n:n for n in names}",
            b"values = {1: 1 + 2}",
            b"values = {1: 2}; more = {}",
            b"values = {1: 2}\nprint('extra')",
            b"values = {1: [2,}",
            b"import os\nvalues = {}",
            b"from __future__ import annotations\nvalues = {}",
            b"from __future__ import unicode_literals as alias\nvalues = {}",
            b"from .__future__ import unicode_literals\nvalues = {}",
            b"# coding: latin-1\nvalues = {1: 2}",
            b"#!/usr/bin/python\r# coding=utf-7\rvalues = {1: 2}",
            b"# coding: utf-8\nvalues = {1: '\xff'}",
            b"values = {1: 2}\n#\0",
            b"values = {'password': 'dummy-example'}",
        )
        for case in cases:
            with self.subTest(source=case), self.assertRaises(ValueError):
                self.file.write_bytes(padded(case))
                self.prepare()

    def test_rejects_unsafe_names_and_unindexed_packages_before_read(self):
        invalid = (
            (),
            self.paths * 2,
            self.paths[:1] * 2,
            self.paths[0],
            (None,),
            *(
                (path,)
                for path in (
                    "",
                    "/src/loom/alpha.py",
                    "src//loom/alpha.py",
                    "src/../loom/alpha.py",
                    "src/loom/./alpha.py",
                    "src/loom/.alpha.py",
                    "src/loom\\alpha.py",
                    "src/loom/../alpha.py",
                    "src/loom/not-a-name.py",
                    "src/loom/for.py",
                    "src/loom/Pα.py",
                    "src/loom/secret_values.py",
                    "src/loom/test_extra.py",
                    "src/loom/__init__.py",
                    "src/loom/__main__.py",
                    "src/loom/alpha.pyc",
                    "src/loom/sitecustomize.py",
                    "src/loom/nested/table.py",
                    "src/other/alpha.py",
                    "src/loom/alpha.py\n",
                    "src/alpha.py",
                    "alpha.py",
                    "loom/alpha.py",
                )
            ),
        )
        with patch.object(literal_tables, "_read", side_effect=AssertionError("Rejected before read")):
            for paths in invalid:
                with self.subTest(paths=paths), self.assertRaises(ValueError):
                    self.prepare(paths)
            for name in ("loom/alpha.py", "loom/ALPHA.py", "loom/alpha/__init__.py", "loom/ALPHA/x.py"):
                with self.subTest(name=name), self.assertRaises(ValueError):
                    collision = replace(self.source, files={**self.source.files, name: b""})
                    literal_tables.prepare(collision, self.root, self.paths[:1])

    def test_links_nonregular_files_and_aliases_are_refused(self):
        alias = self.root / "alias"
        alias.symlink_to(self.root, target_is_directory=True)
        with self.assertRaises(ValueError):
            literal_tables.prepare(self.source, alias, self.paths[:1])
        with self.assertRaises(ValueError):
            self.prepare(("src/loom/ALPHA.py",))
        self.file.unlink()
        self.file.symlink_to(self.root / self.paths[1])
        with self.assertRaises(ValueError):
            self.prepare()
        self.file.unlink()
        self.file.hardlink_to(self.root / self.paths[1])
        with self.assertRaises(ValueError):
            self.prepare()
        self.file.unlink()
        os.mkfifo(self.file)
        with self.assertRaises(ValueError):
            self.prepare()
        moved = self.package.rename(self.root / "moved")
        self.package.symlink_to(moved, target_is_directory=True)
        with self.assertRaises(ValueError):
            self.prepare(self.paths[1:2])

    def test_budgets_include_tests_and_the_generated_probe(self):
        stats = self.source.info()
        with patch.object(literal_tables, "_eligible", side_effect=AssertionError("Rejected before parse")):
            for module, field, limit in (
                (index, "MAX_FILES", stats["files"] + stats["test_files"]),
                (index, "MAX_BYTES", stats["bytes"] + stats["test_bytes"] + index.MAX_FILE_BYTES),
                (isolate, "MAX_FILES", stats["files"] + 1),
                (isolate, "MAX_BYTES", stats["bytes"] + (256 << 10) + index.MAX_FILE_BYTES),
            ):
                with (
                    self.subTest(limit=limit),
                    patch.object(module, field, limit),
                    self.assertRaises(ValueError),
                ):
                    self.prepare()
            for size in (index.MAX_FILE_BYTES, literal_tables.MAX_TABLE_BYTES + 1):
                self.file.write_bytes(padded(size=size))
                with self.assertRaises(ValueError):
                    self.prepare()
            self.file.write_bytes(padded(size=3 << 20))
            (self.root / self.paths[1]).write_bytes(padded(size=(2 << 20) + 1))
            with self.assertRaises(ValueError):
                self.prepare(self.paths[:2])
        (self.root / self.paths[1]).write_bytes(padded(size=2 << 20))
        self.assertEqual(sum(map(len, self.prepare(self.paths[:2]).tables.values())), 5 << 20)

    def test_child_has_fixed_inputs_and_fails_closed_on_timeout_or_failure(self):
        with patch.object(subprocess, "Popen", wraps=subprocess.Popen) as popen:
            self.prepare()
        popen.assert_called_once()
        command = popen.call_args.args[0]
        self.assertIn("-IBS", command)
        self.assertIn(str(probe_worker.MEMORY_BYTES), command)
        self.assertIn(str(probe_worker.CPU_SECONDS), command)
        self.assertNotIn(str(self.root), repr(popen.call_args))
        self.assertNotIn("HOME", popen.call_args.kwargs["env"])
        self.assertEqual(popen.call_args.kwargs["stderr"], subprocess.DEVNULL)
        with (
            patch.object(subprocess, "Popen", side_effect=OSError("private/path")),
            self.assertRaisesRegex(ValueError, "syntax check"),
        ):
            self.prepare()
        with (
            patch.object(literal_tables, "time", Mock(monotonic=Mock(side_effect=[0, 7]))),
            self.assertRaisesRegex(ValueError, "syntax check"),
        ):
            self.prepare()

    def test_verification_binds_source_paths_and_bytes_without_reopening(self):
        layer = self.prepare()
        snap = layer.snapshot
        self.file.write_bytes(padded(b"values = {1: 'two'}"))
        self.assertNotEqual(snap.digest, self.prepare().snapshot.digest)
        self.file.unlink()
        with patch.object(subprocess, "Popen", side_effect=AssertionError("No reparse")):
            literal_tables.verify(snap, layer.tables)
        with self.assertRaises(ValueError):
            literal_tables.prepare(snap, self.root, self.paths[:1])
        for other in (
            self.source,
            replace(snap, digest="0" * 64),
            replace(snap, files={"loom/__init__.py": b"changed"}),
            replace(snap, _stats={**snap._stats, "original_digest": "0" * 64}),
            replace(snap, _stats={**snap._stats, "literal_tables": self.paths[1:2]}),
        ):
            with self.subTest(snapshot=other), self.assertRaises(ValueError):
                literal_tables.verify(other, layer.tables)
        for tables in ({}, {"loom/beta.py": padded()}, {"loom/alpha.py": padded(b"values = {}")}):
            with self.assertRaises(ValueError):
                literal_tables.verify(snap, tables)

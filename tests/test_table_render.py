"""Check generated source as bytes. No checkout or generated module is executed."""

from dataclasses import replace
import hashlib
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from workbench import index, isolate, literal_tables, probe_worker, table_render


def padded(source):
    return (source + b"\n#").ljust(index.MAX_FILE_BYTES + 1, b" ")


class TableRender(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.pkg = self.root / "src/loom"
        self.pkg.mkdir(parents=True)
        (self.pkg / "__init__.py").write_bytes(b"def lookup(x): return x\n")
        (self.root / "test_lookup.py").write_bytes(b"def test_lookup(): pass\n")
        self.path = "src/loom/words.py"
        self.target = "loom/words.py"
        self.file = self.root / self.path
        self.file.write_bytes(padded(b"words = {1: 'one'}"))

    def layer(self, paths=None):
        return literal_tables.prepare(index.scan(self.root), self.root, paths or (self.path,))

    def test_streamed_entries_preserve_types_order_duplicates_and_strings(self):
        # A duplicate on opposite sides of several chunk boundaries checks
        # update order. Embedded punctuation must never act as a delimiter.
        words = [
            f"  '字{n}': [['ā'], ['quote, [square] and brace }}']], # comment: }},\r\n"
            for n in range(14_000)
        ]
        raw = (
            '\ufeff# coding: utf-8\r\n"""Word\r\ntable."""\r\n'
            "from __future__ import unicode_literals\r\n"
            "words = {\r\n 0x10: 'first', '16': [0b10, [r'a\\b',]],\r\n"
            + "".join(words)
            + " 16: 'last', 'end': u'\\x00\\n',\r\n}\r\n"
        ).encode()
        self.file.write_bytes(raw)
        layer = self.layer()
        with (
            patch("ast.parse", side_effect=AssertionError("No host parsing")),
            patch.object(isolate, "run", side_effect=AssertionError("No execution")),
            patch("importlib.import_module", side_effect=AssertionError("No checkout import")),
        ):
            rendered = table_render.prepare(layer)
        info = rendered.info()
        files = rendered.snapshot.files
        main, *parts = info["added"]
        self.assertEqual(main, self.target)
        self.assertGreater(len(parts), 2)
        expected = ["'Word\\ntable.'", "from __future__ import unicode_literals"]
        entries = bytearray()
        for i, path in enumerate(parts):
            self.assertRegex(path, rf"^loom/_sb_table_[a-f0-9]{{16}}_{i}\.py$")
            expected.append(f"from .{Path(path).stem} import data as __part")
            expected.append("words.update(__part)" if i else "words = __part.copy()")
            part = files[path]
            self.assertLessEqual(len(part), 192 << 10)
            self.assertTrue(part.startswith(b"data = {\n") and part.endswith(b"}\n"))
            entries.extend(part[len(b"data = {\n") : -2])
        expected.append("del __part")
        self.assertEqual(files[main], ("\n".join(expected) + "\n").encode())
        self.assertEqual(
            entries,
            (
                "16:'first',\n'16':[2,['a\\\\b']],\n"
                + "".join(f"'字{n}':[['ā'],['quote, [square] and brace }}']],\n" for n in range(14_000))
                + "16:'last',\n'end':'\\x00\\n',\n"
            ).encode(),
        )
        self.assertEqual(layer.tables[main], raw)
        self.assertEqual(self.file.read_bytes(), raw)
        self.assertNotIn(main, layer.snapshot.files)

    def test_receipt_describes_originals_and_every_derived_byte_without_indexing(self):
        second = "src/loom/numbers.py"
        (self.root / second).write_bytes(padded("data = {0x41:'字'}".encode()))
        layer = self.layer((self.path, second))
        self.file.unlink()
        result = table_render.prepare(layer)
        snap = result.snapshot
        info = result.info()
        self.assertEqual(info["mode"], "rendered_tables")
        self.assertTrue(info["caveated"] and info["diagnostics"])
        self.assertEqual(info["original_digest"], layer.info()["original_digest"])
        self.assertEqual(info["literal_digest"], layer.snapshot.digest)
        self.assertEqual(info["digest"], snap.digest)
        self.assertNotIn(snap.digest, (info["literal_digest"], info["original_digest"]))
        self.assertEqual(info["tables"], layer.info()["tables"])
        added = set(snap.files) - set(layer.snapshot.files)
        self.assertEqual(added, set(info["added"]))
        self.assertEqual(len(added), 4)
        self.assertEqual(
            info["derived"],
            [
                {
                    "path": path,
                    "bytes": len(snap.files[path]),
                    "sha256": hashlib.sha256(snap.files[path]).hexdigest(),
                }
                for path in info["added"]
            ],
        )
        self.assertEqual(snap.info()["files"], len(snap.files))
        self.assertEqual(snap.info()["bytes"], sum(map(len, snap.files.values())))
        self.assertEqual(layer.snapshot.symbols, snap.symbols)
        self.assertEqual(layer.snapshot.search("lookup"), snap.search("lookup"))
        for path in (*added, second, self.path):
            self.assertFalse(snap.source(path, 1, 4))
        self.assertEqual(isolate._source_files(snap.files, "loom"), snap.files)
        with self.assertRaises(TypeError):
            snap.files[self.target] = b""
        info["derived"].clear()
        self.assertEqual(len(result.info()["derived"]), 4)
        self.assertEqual(table_render.prepare(layer).snapshot.digest, snap.digest)

    def test_identical_renderings_still_bind_the_original_bytes(self):
        first = table_render.prepare(self.layer())
        self.file.write_bytes(padded(b"# different comment\nwords = {0x01: 'one'}"))
        other = table_render.prepare(self.layer())
        self.assertEqual(first.snapshot.files, other.snapshot.files)
        self.assertNotEqual(first.snapshot.digest, other.snapshot.digest)
        self.assertNotEqual(first.info()["literal_digest"], other.info()["literal_digest"])

    def test_different_chunk_boundaries_bind_the_generated_bytes_and_paths(self):
        self.file.write_bytes(padded(b"words = {1:'" + b"a" * 90_000 + b"', 2:'" + b"b" * 90_000 + b"'}"))
        layer = self.layer()
        one = table_render.prepare(layer)
        with patch.object(table_render, "MAX_MODULE_BYTES", 128 << 10):
            two = table_render.prepare(layer)
        self.assertEqual(one.info()["literal_digest"], two.info()["literal_digest"])
        self.assertEqual(len(one.info()["derived"]), 2)
        self.assertEqual(len(two.info()["derived"]), 3)
        self.assertNotEqual(one.snapshot.digest, two.snapshot.digest)

    def test_rejects_inconsistent_inputs_and_revalidates_the_grammar_in_the_child(self):
        original = self.layer()
        invalid = padded(b"words = {1: value()}")
        with patch.object(subprocess, "Popen", side_effect=AssertionError("Check identity first")):
            for bad in (None, original.snapshot, replace(original, tables={self.target: invalid})):
                with self.assertRaises(ValueError):
                    table_render.prepare(bad)
        for raw in (invalid, padded(b"words = {1: 2}\nmore = 3"), padded(b"# coding: latin-1\nwords={}")):
            with self.assertRaises(ValueError):
                table_render._render(self.target, raw, 3 << 20)

    def test_rejects_colliding_source_modules_and_packages(self):
        rendered = table_render.prepare(self.layer())
        name = Path(rendered.info()["added"][1]).stem
        for path in (f"{name}.py", f"{name.upper()}.py", f"{name}/__init__.py", f"{name}/extra.py"):
            file = self.pkg / path
            file.parent.mkdir(exist_ok=True)
            file.write_bytes(b"data = {}\n")
            with self.subTest(path=path), self.assertRaisesRegex(ValueError, "conflicts"):
                table_render.prepare(self.layer())
            self.assertEqual(file.read_bytes(), b"data = {}\n")
            file.unlink()

    def test_rejects_unsplittable_entries_and_reserves_existing_worker_budgets(self):
        self.file.write_bytes(padded(b"words = {1:'" + b"x" * (192 << 10) + b"'}"))
        with self.assertRaises(ValueError):
            table_render.prepare(self.layer())
        # Three near-limit entries need separate modules and a loader. These
        # budgets fit the original bytes but leave no space for the extra files.
        raw = b"w={" + b",".join([b"1:'" + b"x" * (180 << 10) + b"'"] * 3) + b"}"
        self.file.write_bytes(raw)
        layer = self.layer()
        stats = layer.snapshot.info()
        for module, key, limit in (
            (index, "MAX_FILES", stats["files"] + stats["test_files"] + 1),
            (index, "MAX_BYTES", stats["bytes"] + stats["test_bytes"] + len(raw)),
            (isolate, "MAX_FILES", stats["files"] + 2),
            (isolate, "MAX_BYTES", stats["bytes"] + (256 << 10) + len(raw)),
            (literal_tables, "MAX_TOTAL_BYTES", len(raw)),
        ):
            with self.subTest(key=key, limit=limit), patch.object(module, key, limit):
                literal_tables.verify(layer.snapshot, layer.tables)
                with self.assertRaises(ValueError):
                    table_render.prepare(layer)

    def test_truncated_empty_or_over_limit_child_output_is_rejected(self):
        replies = (
            b"main\0chunk",
            b"main\0",
            b"main\0\0",
            b"main\0" + b"x\0" * 65,
            b"main\0" + b"x" * ((192 << 10) + 1) + b"\0",
        )
        for i, reply in enumerate(replies):
            with (
                self.subTest(reply=i),
                patch.object(subprocess, "Popen"),
                patch.object(table_render, "_exchange", return_value=reply),
                self.assertRaises(ValueError),
            ):
                table_render._render(self.target, b"words = {}", 3 << 20)

    def test_child_has_fixed_inputs_memory_and_timeout_limits(self):
        layer = self.layer()
        with patch.object(subprocess, "Popen", wraps=subprocess.Popen) as popen:
            table_render.prepare(layer)
        popen.assert_called_once()
        command = popen.call_args.args[0]
        self.assertIn("-IBS", command)
        self.assertIn(str(probe_worker.CPU_SECONDS), command)
        self.assertIn(str(probe_worker.MEMORY_BYTES), command)
        self.assertNotIn("HOME", popen.call_args.kwargs["env"])
        self.assertNotIn(str(self.root), repr(popen.call_args))
        self.assertEqual(popen.call_args.kwargs["stderr"], subprocess.DEVNULL)
        with (
            patch.object(subprocess, "Popen", side_effect=OSError("private")),
            self.assertRaises(ValueError),
        ):
            table_render.prepare(layer)
        with (
            patch.object(table_render, "time", Mock(monotonic=Mock(side_effect=[0, 7]))),
            self.assertRaises(ValueError),
        ):
            table_render.prepare(layer)
        with (
            patch.object(table_render.sys, "platform", "darwin"),
            patch.object(isolate, "_mac_monitor", return_value=lambda pid: False),
            self.assertRaises(ValueError),
        ):
            table_render.prepare(layer)

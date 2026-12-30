"""Both literal-table modes are explicit and produce distinct local receipts."""

from copy import deepcopy
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from workbench import __main__ as cli, contract, index, observations, service

BACKEND = os.getenv("STILLBROKEN_TEST_BOX")
FILE = "src/loom/words.py"


class TableIntegration(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.dirs = [Path(directory.name) / k for k in ("before", "after")]
        for folder, value in zip(self.dirs, (1, 2), strict=True):
            pkg = folder / "src/loom"
            pkg.mkdir(parents=True)
            (pkg / "__init__.py").write_text(
                "from .words import words\ndef lookup(key):\n    return words[key]\n"
            )
            # A duplicate key exercises normal dict order semantics in both modes.
            source = f"words = {{'a': 0, 'b': 3, 'a': {value}}}\n#".encode()
            (folder / FILE).write_bytes(source.ljust(index.MAX_FILE_BYTES + 1))
        self.strict = service.open_project(*self.dirs)

    def open(self, render):
        return service.open_project(*self.dirs, table_paths=(FILE,), render_tables=render)

    def test_requires_explicit_path_at_launch(self):
        for render in (True, 1, 0, "off", None):
            with self.assertRaisesRegex(ValueError, "literal-table"):
                service.open_project(*self.dirs, render_tables=render)
        for render in (True, False):
            args = cli._parser().parse_args(
                [
                    "serve",
                    "--project",
                    str(self.dirs[0]),
                    "--literal-table",
                    FILE,
                    *(["--render-tables"] if render else []),
                ]
            )
            self.assertIs(args.render_tables, render)
            self.assertEqual(args.literal_table, [FILE])

    def test_setup_is_disclosed_and_not_indexed_as_an_input(self):
        raw, derived = self.open(False), self.open(True)
        self.assertIsNone(self.strict.caveat)
        self.assertTrue(raw.table_data)
        self.assertIsNone(derived.table_data)
        for side in ("base", "target"):
            a, b, c = (getattr(s, side) for s in (self.strict, raw, derived))
            meta = derived.support[side]
            self.assertEqual(len({a.digest, b.digest, c.digest}), 3)
            self.assertTrue(meta["caveated"])
            self.assertEqual(meta["mode"], "rendered_tables")
            self.assertEqual(meta["original_digest"], a.digest)
            self.assertEqual(meta["literal_digest"], b.digest)
            self.assertEqual(meta["digest"], c.digest)
            self.assertEqual(meta["tables"], raw.support[side]["tables"])
            self.assertEqual([e["path"] for e in meta["derived"]], meta["added"])
            self.assertEqual(a.symbols, c.symbols)
            self.assertTrue(meta["diagnostics"])
        for folder in self.dirs:
            self.assertFalse(list(folder.rglob("_sb_table*")))
            self.assertGreater((folder / FILE).stat().st_size, index.MAX_FILE_BYTES)

    @unittest.skipUnless(BACKEND, "Requires sandboxed execution")
    def test_worker_uses_frozen_snapshot_and_refuses_receipt_substitution(self):
        raw, derived = self.open(False), self.open(True)
        for folder in self.dirs:
            (folder / FILE).write_text("words = {'a': 3}\n")
        for project, other in ((raw, derived), (derived, raw)):
            spec = observations.parse_call("loom.lookup('a')", contract.Catalog(project.base))
            expected = {"status": "ok", "value": 2}
            result = service.execute(project, spec, expected, backend=BACKEND)
            self.assertEqual(result["verdict"], "changed_to_expected", str(result)[:250])
            receipt = result["receipt"]
            self.assertEqual(receipt["schema"], "still-broken.exploratory/1")
            self.assertEqual(service.inspect_receipt(project, receipt), (spec, expected))
            for other_source in (other, self.strict):
                with self.assertRaises(ValueError):
                    service.inspect_receipt(other_source, receipt)
            changed = deepcopy(receipt)
            changed["compatibility"]["base"]["tables"][0]["bytes"] += 1
            with self.assertRaises(ValueError):
                service.inspect_receipt(project, changed)

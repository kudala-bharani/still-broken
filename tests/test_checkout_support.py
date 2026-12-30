"""Synthetic, offline checks for explicit generated-version support."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from workbench import checkout_support, index, isolate


EXPORT = """\
from .api import scale
from ._version import __version__
__all__ = ["scale", "__version__"]
"""
API = "def scale(number): return number * 2\n"


class CheckoutSupportTests(unittest.TestCase):
    def snapshot(self, init=EXPORT, api=API, *, package="units", extra=None):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            files = {
                f"src/{package}/__init__.py": init,
                f"src/{package}/api.py": api,
                "tests/test_api.py": "def test_scale(): pass\n",
                **(extra or {}),
            }
            for name, source in files.items():
                target = root / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(source, encoding="utf-8")
            return index.scan(root)

    def assert_untouched(self, snapshot):
        support = checkout_support.prepare(snapshot, version_files=True)
        self.assertIs(support.snapshot, snapshot)
        self.assertFalse(support.caveated)
        self.assertEqual(support.info()["added"], [])
        self.assertEqual(support.info()["original_digest"], support.info()["digest"])
        return support.info()["diagnostics"]

    def test_default_only_diagnoses_without_reopening_the_checkout(self):
        snapshot = self.snapshot()
        support = checkout_support.prepare(snapshot)
        self.assertIs(support.snapshot, snapshot)
        details = support.info()
        self.assertEqual(details["mode"], "strict")
        self.assertEqual(details["added"], [])
        self.assertFalse(details["caveated"])
        self.assertIn("units/_version.py", " ".join(details["diagnostics"]))
        self.assertNotIn(tempfile.gettempdir(), json.dumps(details))
        for not_boolean in ("false", "yes", 1, 0, None):
            with self.subTest(value=not_boolean), self.assertRaises(ValueError):
                checkout_support.prepare(snapshot, version_files=not_boolean)

    def test_opt_in_changes_only_the_execution_copy(self):
        snap = self.snapshot()
        original = dict(snap.files)
        support = checkout_support.prepare(snap, version_files=True)
        runtime = support.snapshot
        info = support.info()
        self.assertTrue(support.caveated)
        self.assertEqual(info["mode"], "version_files")
        self.assertEqual(info["added"], ["units/_version.py"])
        self.assertEqual(info["original_digest"], snap.digest)
        self.assertEqual(info["digest"], runtime.digest)
        self.assertIn("0+unknown", json.dumps(info))
        added = b'__version__ = "0+unknown"\n'
        self.assertEqual(snap.files, original)
        self.assertEqual(runtime.files, {**original, "units/_version.py": added})
        self.assertEqual(runtime.info()["files"], snap.info()["files"] + 1)
        self.assertEqual(runtime.info()["bytes"], snap.info()["bytes"] + len(added))
        self.assertEqual(runtime.info()["compatibility_version_file"], "units/_version.py")
        self.assertEqual(runtime.info()["original_digest"], snap.digest)
        self.assertEqual(runtime.symbols, snap.symbols)
        self.assertEqual(runtime.search("scale"), snap.search("scale"))
        self.assertEqual(runtime.source("src/units/__init__.py", 1, 10), EXPORT)
        self.assertFalse(runtime.source("units/_version.py", 1, 1))
        self.assertFalse(runtime.source("src/units/_version.py", 1, 1))
        with self.assertRaises(TypeError):
            runtime.files["units/_version.py"] = b""
        info["added"].clear()
        self.assertEqual(support.info()["added"], ["units/_version.py"])
        for mode in (True, False):
            with self.assertRaisesRegex(ValueError, "original"):
                checkout_support.prepare(runtime, version_files=mode)

    def test_execution_digest_binds_original_bytes_and_support_policy(self):
        snap = self.snapshot()

        def digest(indexed):
            return checkout_support.prepare(indexed, version_files=True).snapshot.digest

        marked = digest(snap)
        self.assertRegex(marked, "^[0-9a-f]{64}$")
        self.assertNotEqual(marked, snap.digest)
        self.assertEqual(marked, digest(self.snapshot()))
        self.assertNotEqual(marked, digest(self.snapshot(api=API + "# changed\n")))
        real = self.snapshot(extra={"src/units/_version.py": '__version__ = "0+unknown"\n'})
        self.assertNotEqual(marked, real.digest)
        with patch.object(checkout_support, "_VERSION_FILE", b'__version__ = "0+other"\n'):
            self.assertNotEqual(marked, digest(snap))

    def test_absolute_local_reexport_and_literal_collections(self):
        init = """\
"A unit conversion package."
from __future__ import annotations
__lazy_modules__ = {"widgets._version", "widgets.api"}
from widgets._version import (
    __version__,
)
from widgets.api import scale
__all__ = ("__version__", "scale")
"""
        snap = self.snapshot(init, package="widgets")
        support = checkout_support.prepare(snap, version_files=True)
        self.assertEqual(support.info()["added"], ["widgets/_version.py"])

    def test_preserves_existing_modules_and_packages_even_with_case_differences(self):
        for target in ("_version.py", "_version/__init__.py", "_Version.py", "_version/helper.py"):
            with self.subTest(target=target):
                snap = self.snapshot(extra={"src/units/" + target: '__version__ = "3.1"\n'})
                self.assertEqual(self.assert_untouched(snap), [])

    def test_unrelated_imports_comments_or_fallbacks_do_not_request_a_file(self):
        for init in (
            '# from ._version import __version__\n__version__ = "1.2"\n',
            '"""from ._version import __version__"""',
            "from remote._version import __version__",
            "from .version import __version__",
            "from importlib.metadata import version\n__version__ = version('units')",
            'try:\n    from ._version import __version__\nexcept ImportError:\n    __version__ = "dev"\n',
            "if False:\n    from ._version import __version__",
        ):
            with self.subTest(source=init):
                self.assertEqual(self.assert_untouched(self.snapshot(init)), [])

    def test_declines_nontrivial_initializers_and_non_metadata_imports(self):
        for init in (
            "from ._version import __version__",
            "from ._version import get_versions",
            EXPORT.replace("import __version__", "import __version__, version_tuple"),
            EXPORT.replace("import __version__", "import version as __version__"),
            EXPORT.replace('"__version__"', '"other"'),
            EXPORT + "from .api import *",
            EXPORT + "from .api import names as __all__",
            EXPORT + "from .api import root as __path__",
            "__path__ = ['different']\n" + EXPORT,
            EXPORT + "value = __version__",
            EXPORT + "if __version__: scale = None",
            EXPORT + "def current(): return __version__",
            EXPORT + "print(__version__)",
            EXPORT + "__all__ = []",
        ):
            with self.subTest(source=init):
                self.assertTrue(self.assert_untouched(self.snapshot(init)))

    def test_other_modules_using_the_version_block_support(self):
        for source in (
            "from ._version import __version__",
            "import units\nbranch = units.__version__",
            "import units\nbranch = getattr(units, '__version__')",
        ):
            with self.subTest(source=source):
                self.assertTrue(self.assert_untouched(self.snapshot(api=source)))

    def test_multiple_initializers_and_standard_library_names_are_ambiguous(self):
        multiple = self.snapshot(extra={"src/toolshed/__init__.py": EXPORT})
        self.assertTrue(self.assert_untouched(multiple))
        self.assertTrue(self.assert_untouched(self.snapshot(package="json")))

    def test_filtered_real_source_and_limits_block_additions(self):
        syntax = self.snapshot(extra={"src/units/_version.py": "def invalid("})
        self.assertTrue(self.assert_untouched(syntax))
        snap = self.snapshot()
        with patch.object(index, "MAX_FILES", 3):
            self.assertTrue(self.assert_untouched(snap))
        with patch.object(index, "MAX_BYTES", snap.info()["bytes"] + snap.info()["test_bytes"]):
            self.assertTrue(self.assert_untouched(snap))

    def test_parser_failure_falls_back_to_unchanged_bytes_and_bounded_diagnostics(self):
        snap = self.snapshot()
        for failure in (OSError("/private/data"), subprocess.TimeoutExpired("parse", 3)):
            with patch.object(checkout_support.subprocess, "run", side_effect=failure):
                messages = self.assert_untouched(snap)
                self.assertTrue(messages)
                self.assertNotIn("/private/data", json.dumps(messages))

    @unittest.skipUnless(os.getenv("STILLBROKEN_TEST_BOX") == "macos", "Requires the macOS probe")
    def test_isolated_public_call_and_unrelated_failure(self):
        spec = {"module": "units.api", "function": "scale", "args": [5], "kwargs": {}}

        def run(snap, enabled):
            support = checkout_support.prepare(snap, version_files=enabled)
            return isolate.run(support.snapshot.files, spec, backend="macos")

        original = self.snapshot()
        self.assertEqual(run(original, False).get("detail"), "Package import failed.")
        self.assertEqual(run(original, True).get("value"), 10)
        broken = self.snapshot(api="from .missing import thing\n" + API)
        self.assertEqual(run(broken, True).get("detail"), "Package import failed.")

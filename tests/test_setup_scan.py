"""Additional setup advice stays specific to the selected frozen import path."""

from dataclasses import replace
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

from tests.test_setup_guidance import NESTED, VERSIONED, project, snapshot
from workbench import isolate, readiness, setup_scan


def package(helper, *, entry="from .helper import spin", init="", **others):
    return snapshot(
        {
            "src/loom/__init__.py": init,
            "src/loom/api.py": entry + "\ndef weave(): return 1",
            "src/loom/helper.py": helper + "\ndef spin(): return 2",
            **others,
        }
    )


class SetupScan(unittest.TestCase):
    def inspect(self, source, module="loom.api"):
        return setup_scan.inspect(project(source), module)

    def test_direct_helper_imports_omitted_directory(self):
        for entry, helper in (
            ("from .helper import spin", "from ._vendor.library import value"),
            ("import loom.helper", "import loom.tools.parsers"),
            ("from . import helper", "from loom.vendor import parsers"),
            ("from loom.helper import spin", "from .tests.samples import example"),
        ):
            with self.subTest(entry=entry):
                before = package(helper, entry=entry)
                self.assertEqual(readiness.inspect(project(before), "loom.api"), ())
                (row,) = self.inspect(before)
                self.assertEqual(row[:2], ("base", "module"))
                self.assertIn("src/loom/helper.py", row[2])
                self.assertIn("index skips", row[2])

    def test_initializer_import_and_nested_relative_resolution(self):
        before = snapshot(
            {
                "loom/__init__.py": "from .inner.reader import spin",
                "loom/inner/__init__.py": "",
                "loom/inner/reader.py": "from .tools import path\ndef spin(): pass",
                "loom/api.py": "def weave(): pass",
            }
        )
        (row,) = self.inspect(before)
        self.assertIn("loom.inner.tools", row[2])
        self.assertNotIn("loom.tools", row[2])

    def test_conditional_imports_unrelated_modules_and_attributes_are_ignored(self):
        for entry, helper in (
            ("try:\n from .helper import spin\nexcept ImportError: pass", "import loom.tools"),
            ("if TYPE_CHECKING:\n import loom.helper", "import loom.tools"),
            ("from .helper import spin", "try:\n import loom.tools\nexcept ImportError: pass"),
            ("from .helper import spin", "def deferred():\n import loom.tools"),
            ("from .helper import spin", "from loom import tools"),
            ("import loom.helper", "from . import _vendor"),
            ("from .helper import spin", "from ..tools import path"),
            ("from .helper import spin", "from .passwords import name"),
            ("from .helper import spin", "from .unrelated import extra"),
            ("from .helper import spin", "comment = 'from .tools import path'"),
            ("from .helper import spin", "from .unlisted import tools"),
            ("from .helper import spin", "raise RuntimeError()\nimport loom.tools"),
        ):
            with self.subTest(entry=entry, helper=helper):
                before = package(helper, entry=entry, **{"src/loom/unrelated.py": "import loom.tools"})
                self.assertEqual(self.inspect(before), ())
        for init in ("helper = object()", "def __getattr__(name): return 3"):
            before = package("import loom.tools", entry="from . import helper", init=init)
            self.assertEqual(self.inspect(before), ())

    def test_import_cycle_and_edge_limit(self):
        before = package("from .api import weave\nimport loom.tools", init="from . import helper")
        self.assertEqual(len(self.inspect(before)), 1)
        too_late = package("import os\n" * 256 + "import loom.tools")
        self.assertEqual(self.inspect(too_late), ())

    def test_staged_module_and_unverified_helper_are_ignored(self):
        before = package("from ._vendor.tools import parse")
        for path in (
            "loom/_vendor.py",
            "loom/_VENDOR/__init__.py",
            "loom/_vendor/other.py",
            "loom/helper.py",
        ):
            with self.subTest(path=path):
                self.assertEqual(self.inspect(replace(before, files={**before.files, path: b""})), ())
        texts = dict(before._texts)
        del texts["src/loom/helper.py"]
        self.assertEqual(self.inspect(replace(before, _texts=texts)), ())

    def test_version_metadata_alongside_other_imports(self):
        for lookup in (
            "import importlib.metadata as md\nimport json\n__version__ = md.version('loom')",
            "from importlib import metadata\nVERSION = metadata.version(__package__)",
            "from importlib.metadata import distribution as dist\nrelease = dist('Loom').version",
            "from importlib.metadata import metadata\nrelease = metadata('loom')['Version']",
        ):
            with self.subTest(lookup=lookup):
                before = package(lookup)
                (row,) = self.inspect(before)
                self.assertEqual(row[:2], ("base", "metadata"))
                self.assertIn("src/loom/helper.py", row[2])
                active = replace(project(before), support={"base": {"distribution": "loom"}})
                self.assertEqual(setup_scan.inspect(active, "loom.api"), ())
        for export in ("__version__", "version as __version__"):
            (row,) = self.inspect(package("from ._version import " + export))
            self.assertEqual(row[1], "module")
            self.assertIn("generates _version.py", row[2])

    def test_ambiguous_version_reads(self):
        for lookup in (
            "version('other')",
            "version(__name__)",
            "version(other)",
            "if testing:\n version('loom')",
            "try:\n version('loom')\nexcept Exception: pass",
            "version = custom\nversion('loom')",
            "if maybe:\n version = fallback\nversion('loom')",
            "def version(name): return '1'\nversion('loom')",
            "__package__ = 'other'\nversion(__package__)",
        ):
            with self.subTest(lookup=lookup):
                self.assertEqual(
                    self.inspect(package("from importlib.metadata import version\n" + lookup)), ()
                )

    def test_required_native_loads_and_aliases(self):
        for statement in (
            "import ctypes\nlib = ctypes.CDLL('/tmp/private-library.so')",
            "import ctypes as c\nc.cdll.LoadLibrary('private-library')",
            "from ctypes import CDLL as load\nlib = load('private-library')",
        ):
            with self.subTest(statement=statement):
                (row,) = self.inspect(package(statement))
                self.assertEqual(row[:2], ("base", "dependency"))
                self.assertIn("src/loom/helper.py", row[2])
                self.assertIn("ctypes", row[2])
                self.assertNotIn("private-library", row[2])

    def test_called_loader_must_require_a_library(self):
        helper = (
            "import ctypes\n"
            "def load():\n"
            " for lib in ['a', 'b']:\n"
            "  try: return ctypes.CDLL(lib)\n"
            "  except OSError: pass\n"
            " else: raise ImportError('missing')"
        )
        for entry in (
            "from . import helper\nlib = helper.load()",
            "from .helper import load as start\nlib = start()",
        ):
            with self.subTest(entry=entry):
                (row,) = self.inspect(package(helper, entry=entry))
                self.assertIn("src/loom/helper.py", row[2])
                self.assertIn("ctypes", row[2])
                fallback = helper.replace("raise ImportError('missing')", "return None")
                self.assertEqual(self.inspect(package(fallback, entry=entry)), ())
        for entry in (
            "from . import helper",
            "from . import helper\nif maybe:\n helper.load()",
            "from . import helper\ntry: helper.load()\nexcept ImportError: pass",
            "from . import helper\nhelper = other\nhelper.load()",
        ):
            self.assertEqual(self.inspect(package(helper, entry=entry)), ())

    def test_platform_dispatch_requires_a_load_on_both_worker_platforms(self):
        loader = (
            "from ctypes import CDLL as open_shared\n"
            "import sys as system\n"
            "def codec(name, alternatives=()):\n"
            " handle = None\n"
            " for path in (name, *alternatives):\n"
            "  try: handle = open_shared(path)\n"
            "  except OSError: pass\n"
            " if handle:\n"
            "  return handle\n"
            " else:\n"
            "  raise ImportError('missing library')\n"
        )
        branches = (
            "if system.platform.startswith('linux'):\n"
            " encode = codec('binary.so').encode\n"
            "elif system.platform == 'darwin':\n"
            " encode = codec('binary.dylib').encode"
        )
        (row,) = self.inspect(package(loader + branches))
        self.assertEqual(row[:2], ("base", "dependency"))
        self.assertIn("ctypes", row[2])
        self.assertNotIn("binary", row[2])
        for source in (
            loader + branches.replace("darwin", "win32"),
            loader + branches.replace("codec('binary.so').encode", "fallback"),
            loader + branches.replace("codec('binary.so')", "codec()"),
            loader + branches.replace("codec('binary.so')", "codec(variable)"),
            loader + branches.replace("if system", "if enabled and system"),
            loader + "system = fake\n" + branches,
            loader + "codec = other\n" + branches,
            loader.replace("raise ImportError('missing library')", "return fallback") + branches,
            loader.replace("except OSError: pass", "except OSError: handle = fallback") + branches,
            loader.replace("open_shared(path)", "other(path)") + branches,
        ):
            with self.subTest(source=source):
                self.assertEqual(self.inspect(package(source)), ())

    def test_unconditional_native_requirement_can_differ_by_platform(self):
        source = (
            "import ctypes\n"
            "from sys import platform\n"
            "if platform == 'darwin':\n"
            " lib = ctypes.CDLL('codec.dylib')\n"
            "else:\n"
            " lib = ctypes.cdll.LoadLibrary('codec.so')"
        )
        self.assertIn("ctypes", self.inspect(package(source))[0][2])
        for fallback in (
            "if enabled: lib = ctypes.CDLL('codec.so')",
            "try: lib = ctypes.CDLL('codec.so')\n except OSError: pass",
            "lib = ctypes.CDLL(None)",
        ):
            alternative = source.replace("lib = ctypes.cdll.LoadLibrary('codec.so')", fallback)
            self.assertEqual(self.inspect(package(alternative)), ())

    def test_native_probes_fallbacks_and_shadowed_loaders(self):
        for statement in (
            "ctypes.c_int(3)",
            "ctypes.CDLL(None)",
            "ctypes.CDLL('name', handle=h)",
            "ctypes.util.find_library('name')",
            "if enabled:\n ctypes.CDLL('name')",
            "try:\n ctypes.CDLL('name')\nexcept OSError: pass",
            "def deferred(): return ctypes.CDLL('name')",
            "def current(name=None): return ctypes.CDLL(name)\nlib = current()",
            "ctypes = custom\nctypes.CDLL('name')",
            "ctypes.CDLL = custom\nctypes.CDLL('name')",
            "library = ctypes.CDLL('name') if enabled else None",
        ):
            with self.subTest(statement=statement):
                self.assertEqual(self.inspect(package("import ctypes\n" + statement)), ())

    def test_original_clues_and_revision_scopes(self):
        for files, module in ((NESTED, "src.loom.api"), (VERSIONED, "loom.api")):
            source = snapshot(files)
            prior = readiness.inspect(project(source), module)
            self.assertEqual(self.inspect(source, module), prior)
            self.assertEqual(list(setup_scan._clues(source, module, {})), [row[1:] for row in prior])
        before = package("import loom.tools")
        after = package("import ctypes\nlibrary = ctypes.CDLL('libloom.so')")
        rows = setup_scan.inspect(project(before, after), "loom.api")
        self.assertEqual([r[:2] for r in rows], [("base", "module"), ("target", "dependency")])
        rows = setup_scan.inspect(project(before, before), "loom.api")
        self.assertCountEqual([r[:2] for r in rows], [("both", "module"), ("both", "identical")])

    def test_only_the_bounded_child_parses_and_no_checkout_code_runs(self):
        before = package("import ctypes\nlib = ctypes.CDLL('libloom.so')\nraise RuntimeError()")
        original = before.digest, dict(before.files)
        with (
            patch("ast.parse", side_effect=AssertionError("No host parser")),
            patch("importlib.import_module", side_effect=AssertionError("No checkout imports")),
            patch.object(Path, "read_bytes", side_effect=AssertionError("No file reads")),
            patch.object(isolate, "run", side_effect=AssertionError("No project execution")),
        ):
            (row,) = self.inspect(before)
        self.assertIn("native library", row[2])
        self.assertEqual(original, (before.digest, dict(before.files)))

    def test_parser_caps_and_bad_output_cannot_supply_instructions(self):
        before = package("import loom.tools")
        for output in (b"", b"-1", b"{}", b"[[0, 123456]]", b"[[false, 0]]", b'[[1, "/tmp/file"]]'):
            with patch.object(
                subprocess, "run", return_value=subprocess.CompletedProcess([], 0, stdout=output)
            ):
                self.assertEqual(setup_scan._extra(before, "loom.api", {}, set()), [])
        for error in (
            OSError(),
            subprocess.TimeoutExpired("worker", 2),
            subprocess.CalledProcessError(1, []),
        ):
            with patch.object(subprocess, "run", side_effect=error):
                self.assertEqual(setup_scan._extra(before, "loom.api", {}, set()), [])
        ordinary = package("import os\nimport ctypes\nimport importlib.resources\nlabel = 'loom.version'")
        with patch.object(subprocess, "run", side_effect=AssertionError("No additional worker needed")):
            self.assertEqual(setup_scan._extra(ordinary, "loom.api", {}, set()), [])
            with patch.object(setup_scan, "_MAX_INPUT", 1):
                self.assertEqual(setup_scan._extra(before, "loom.api", {}, set()), [])

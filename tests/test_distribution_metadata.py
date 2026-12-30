"""Source evidence, opt-in restrictions and identity for synthetic .dist-info."""

from collections import Counter
from dataclasses import replace
import hashlib
import json
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

from workbench import distribution, index, isolate


LOOKUP = "from importlib.metadata import version\n__version__=version(__name__)\n"
FALLBACK = """from .api import label
try:
    import importlib.metadata as importlib_metadata
except ImportError:
    import importlib_metadata

__version__ = importlib_metadata.version(__name__)
__all__ = ['label','__version__']
"""
API = "def label(value): return str(value)\n"


def snapshot(init=LOOKUP, *, extra=None, package="loom"):
    files = {
        f"src/{package}/__init__.py": init.encode(),
        f"src/{package}/api.py": API.encode(),
        "tests/test_api.py": b"def test_label(): pass",
        **(extra or {}),
    }
    stats = Counter()
    plan = index._plan("project", {k: len(v) for k, v in files.items()}, stats)
    return index._snapshot("project", plan, {path: files[path] for path in plan}, stats)


class DistributionMetadata(unittest.TestCase):
    def test_one_inert_record_preserves_sources_index_and_tests(self):
        source = snapshot(FALLBACK)
        with (
            patch("pathlib.Path.read_bytes", side_effect=AssertionError("No checkout access")),
            patch("ast.parse", side_effect=AssertionError("No host parsing")),
            patch("importlib.import_module", side_effect=AssertionError("No checkout imports")),
            patch.object(isolate, "run", side_effect=AssertionError("No automatic probes")),
        ):
            layer = distribution.prepare(source, "loom")
        opt = layer.snapshot
        info = layer.info()
        self.assertTrue(info["caveated"])
        self.assertEqual(info["distribution"], "loom")
        self.assertEqual(info["version"], "0+unknown")
        self.assertEqual(info["original_digest"], source.digest)
        self.assertEqual(info["digest"], opt.digest)
        self.assertNotEqual(opt.digest, source.digest)
        self.assertEqual(info["added"], ["loom-0+unknown.dist-info/METADATA"])
        data = b"Metadata-Version: 2.1\nName: loom\nVersion: 0+unknown\n\n"
        self.assertEqual(info["metadata_sha256"], hashlib.sha256(data).hexdigest())
        self.assertIs(opt.files, source.files)
        self.assertEqual(opt.symbols, source.symbols)
        self.assertEqual(opt.search("label"), source.search("label"))
        self.assertEqual(opt.source("src/loom/__init__.py", 1, 30), FALLBACK)
        self.assertFalse(opt.source(info["added"][0], 1, 2))
        self.assertNotIn(info["added"][0], opt.files)
        self.assertNotIn("distribution_metadata", source.info())
        info["added"].clear()
        self.assertEqual(len(layer.info()["added"]), 1)
        self.assertNotIn(str(Path.cwd()), json.dumps(layer.info()))

    def test_accepts_direct_stdlib_aliases_only(self):
        for init in (
            LOOKUP,
            FALLBACK,
            LOOKUP + "del version\n",
            'import importlib.metadata\n__version__=importlib.metadata.version("loom")',
            "from importlib import metadata as m\n__version__=m.version(__name__)",
            'from importlib.metadata import version as release\n__version__=release("loom")',
        ):
            with self.subTest(init=init):
                layer = distribution.prepare(snapshot(init), "loom")
                distribution.verify(layer.snapshot, "loom")
        named = distribution.prepare(snapshot(package="cloth_tools"), "cloth_tools")
        self.assertEqual(named.info()["added"], ["cloth_tools-0+unknown.dist-info/METADATA"])

    def test_declines_indirect_ambiguous_and_version_dependent_lookups(self):
        for init in (
            "# " + LOOKUP.replace("\n", "\n# "),
            repr(LOOKUP),
            LOOKUP.replace("version(__name__)", 'version("other")'),
            LOOKUP.replace("version(__name__)", 'version("LOOM")'),
            LOOKUP.replace("version(__name__)", "version(__package__)"),
            LOOKUP.replace("version(__name__)", "version(distribution_name=__name__)"),
            LOOKUP.replace("importlib.metadata", "importlib_metadata"),
            LOOKUP.replace("importlib.metadata", "other.metadata"),
            LOOKUP.replace("__version__=", "if active:\n    __version__="),
            LOOKUP.replace("__version__=", "version=other\n__version__="),
            LOOKUP.replace("__version__=", "unused=__version__="),
            "from other import *\n" + LOOKUP,
            "from other import label as __name__\n" + LOOKUP,
            "from other import thing as ImportError\n" + FALLBACK,
            FALLBACK.replace("except ImportError:", "except Exception:"),
            FALLBACK.replace("import importlib_metadata\n", "import other as importlib_metadata\n"),
            FALLBACK.replace("import importlib_metadata\n", "import importlib_metadata\n    f()\n"),
            LOOKUP + "flag = __version__.startswith('0')",
            LOOKUP + "other = version(__name__)",
            LOOKUP + "other = globals()['__version__']",
            LOOKUP + "__version__='override'",
            LOOKUP + "from another import release as __version__",
            "from ._version import __version__",
        ):
            with self.subTest(init=init), self.assertRaises(ValueError):
                distribution.prepare(snapshot(init), "loom")

    def test_name_is_an_exact_local_top_level_component(self):
        source = snapshot()
        invalid = (
            "",
            ".",
            "..",
            "LOOM",
            "/tmp",
            "loom/../../other",
            "loom.sub",
            "loom-1",
            "loom\\pkg",
            "loom\nVersion: 4",
            "loom\0",
            "loom_",
            "_loom",
            "1loom",
            "löö m",
            "аpi",
            "class",
            "sys",
            "importlib_metadata",
            "sitecustomize",
            "credentials",
            "a" * 65,
            False,
            None,
            [],
        )
        with patch.object(subprocess, "run", side_effect=AssertionError("Rejected before parsing")):
            for name in invalid:
                with self.subTest(name=name), self.assertRaises(ValueError):
                    distribution.prepare(source, name)
        for package in ("json", "sys", "credentials", "importlib_metadata", "sitecustomize", "workbench"):
            with self.subTest(package=package), self.assertRaises(ValueError):
                distribution.prepare(snapshot(package=package), package)

    def test_missing_mismatched_or_incomplete_source_fails_closed(self):
        source = snapshot()
        all_text = source._texts
        for invalid in (
            replace(source, _texts={}),
            replace(source, _texts={**all_text, "src/loom/__init__.py": "# different"}),
            replace(source, _stats={**source._stats, "truncated": True}),
            replace(source, _stats={**source._stats, "skipped": {"symlink": 1}}),
            replace(source, files={**source.files, "loom-0+unknown.dist-info/METADATA": b"bad"}),
            replace(source, files={**source.files, "importlib.py": b""}),
            replace(source, files={**source.files, "LOOM/sub.py": b""}),
            snapshot(extra={"src/loom/bad.py": b"from . import __version__"}),
            snapshot(extra={"src/loom/bad.py": b"import importlib.metadata"}),
        ):
            with self.subTest(snapshot=invalid), self.assertRaises(ValueError):
                distribution.prepare(invalid, "loom")

    def test_parser_is_disposable_bounded_and_fails_closed(self):
        source = snapshot()
        with patch.object(subprocess, "run", wraps=subprocess.run) as reader:
            distribution.prepare(source, "loom")
        reader.assert_called_once()
        command = reader.call_args.args[0]
        self.assertIn("-IBS", command)
        self.assertEqual(reader.call_args.kwargs["input"], LOOKUP.encode())
        self.assertLessEqual(reader.call_args.kwargs["timeout"], 3)
        self.assertNotIn("HOME", reader.call_args.kwargs["env"])
        for error in (OSError("/private/path"), subprocess.TimeoutExpired("parser", 2)):
            with (
                patch.object(subprocess, "run", side_effect=error),
                self.assertRaisesRegex(ValueError, "metadata"),
            ):
                distribution.prepare(source, "loom")
        with patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0, b"yes\nno")):
            with self.assertRaises(ValueError):
                distribution.prepare(source, "loom")

    def test_limits_include_metadata_tests_and_generated_checks(self):
        source = snapshot()
        stats = source.info()
        for module, field, limit in (
            (index, "MAX_FILES", stats["files"] + stats["test_files"]),
            (index, "MAX_BYTES", stats["bytes"] + stats["test_bytes"]),
            (isolate, "MAX_FILES", len(source.files) + 1),
            (isolate, "MAX_BYTES", stats["bytes"] + 256 * 1024),
        ):
            with (
                self.subTest(field=field, limit=limit),
                patch.object(module, field, limit),
                self.assertRaises(ValueError),
            ):
                distribution.prepare(source, "loom")

    def test_identity_binds_setup_package_and_all_python_bytes(self):
        both = snapshot(extra={"src/ribbon/__init__.py": LOOKUP.encode()})
        a = distribution.prepare(both, "loom").snapshot
        b = distribution.prepare(both, "ribbon").snapshot
        self.assertNotEqual(a.digest, b.digest)
        self.assertEqual(a.digest, distribution.prepare(both, "loom").snapshot.digest)
        with self.assertRaises(ValueError):
            distribution.prepare(a, "loom")
        for other in (
            both,
            b,
            replace(a, digest="0" * 64),
            replace(a, files={**a.files, "loom/api.py": b"# edited"}),
        ):
            with self.subTest(snap=other), self.assertRaises(ValueError):
                distribution.verify(other, "loom")
        with patch.object(distribution, "VERSION", "0+another"):
            with self.assertRaises(ValueError):
                distribution.verify(a, "loom")

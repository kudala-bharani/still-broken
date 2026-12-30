"""A directly imported version module can need inert installed metadata too."""

from collections import Counter
from dataclasses import replace
import hashlib
import json
import subprocess
import unittest
from unittest.mock import patch

from workbench import distribution, index, setup_guidance


INIT = '''"""Public surface."""
__all__ = ("label", "options", "__version__")
from . import options
from ._version import __version__
from .api import render as label
'''
VERSION = """from importlib import metadata
__version__ = metadata.version("loom")
"""
DISPLAY = (
    VERSION
    + """_BINARY = __file__.endswith((".so", ".pyd"))
_RELEASE = f"{__version__} (binary {'yes' if _BINARY else 'no'})"
"""
)
CLI = """import argparse
from ._version import _RELEASE
HELP = f"Release {_RELEASE}"

def build():
    parser = argparse.ArgumentParser(usage=HELP, add_help=False)
    group = parser.add_argument_group("general")
    group.add_argument("--version", action="version", version=_RELEASE)
    return parser

def show():
    print(HELP)
"""
OPTIONS = """from importlib.metadata import EntryPoints

def plugins(group: str) -> "EntryPoints":
    from importlib.metadata import entry_points as ep
    return ep(group=group)
"""
API = "def render(value): return str(value)\n"
STAMP = """from ._version import _RELEASE
BANNER = rf"Welcome to release {_RELEASE}"
__doc__ = f"Terminal header: {BANNER}"
"""
DELEGATED = """import argparse
from ._version import _RELEASE
from .stamp import BANNER
GUIDE = f"{BANNER} See --help for options"

def build():
    parser = argparse.ArgumentParser(description="Run a check", add_help=False)
    group = parser.add_argument_group("general")
    group.add_argument("--vn", "--version-number", action="version", version=_RELEASE)
    return parser

def show(short):
    if short:
        print(BANNER)
        return
    print(GUIDE)
"""
FIXED = """__all__ = ("load",)
__version__ = "2.4.1"
from ._decode import load
"""


def snapshot(extra=None):
    files = {
        "src/loom/__init__.py": INIT.encode(),
        "src/loom/_version.py": DISPLAY.encode(),
        "src/loom/cli.py": CLI.encode(),
        "src/loom/options.py": OPTIONS.encode(),
        "src/loom/api.py": API.encode(),
        **(extra or {}),
    }
    skipped = Counter()
    plan = index._plan("sample", {key: len(data) for key, data in files.items()}, skipped)
    return index._snapshot("sample", plan, files, skipped)


class PassiveDistributionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = snapshot()

    def changed(self, **modules):
        files = self.source.files.copy()
        texts = self.source._texts.copy()
        for name, value in modules.items():
            path = f"loom/{name}.py"
            files[path] = value.encode()
            texts["src/" + path] = value
        return replace(self.source, files=files, _texts=texts)

    def delegated(self, stamp=STAMP, cli=DELEGATED, fixed=FIXED, **changes):
        modules = {
            "stamp": stamp,
            "cli": cli,
            "_bundled/codec/__init__": fixed,
            "_bundled/codec/_decode": "def load(value): return value",
            **changes,
        }
        return snapshot({f"src/loom/{name}.py": text.encode() for name, text in modules.items()})

    def test_private_banner_and_fixed_nested_release(self):
        source = self.delegated()
        self.assertIn("loom/_bundled/codec/__init__.py", source.files)
        with patch("ast.parse", side_effect=AssertionError("No host parsing")):
            layer = distribution.prepare(source, "loom")
        self.assertTrue(layer.info()["caveated"])
        self.assertEqual(layer.info()["version"], "0+unknown")
        self.assertIs(layer.snapshot.files, source.files)
        distribution.verify(layer.snapshot, "loom")
        standalone = "import argparse\nfrom .stamp import BANNER\ndef build():\n    return None\n"
        help_only = standalone.replace(
            "return None", "parser = argparse.ArgumentParser(usage=BANNER)\n    return parser"
        )
        distribution.prepare(self.delegated(cli=help_only, stamp=STAMP.split("__doc__")[0]), "loom")
        with self.assertRaises(ValueError):
            distribution.prepare(self.delegated(cli=standalone), "loom")
        for path in ("src/loom/stamp.py", "src/loom/_bundled/codec/__init__.py"):
            texts = source._texts.copy()
            texts.pop(path)
            with self.subTest(path=path), self.assertRaises(ValueError):
                distribution.prepare(replace(source, _texts=texts), "loom")

    def test_display_provider_is_only_one_plain_interpolation_and_optional_help(self):
        for stamp in (
            STAMP + "import foreign",
            STAMP + "BANNER = 'new'",
            STAMP + "def current(): return BANNER",
            STAMP.replace("_RELEASE}", "_RELEASE.upper()}"),
            STAMP.replace("_RELEASE}", "_RELEASE!r}"),
            STAMP.replace("_RELEASE}", "_RELEASE}{plugin()}"),
            STAMP.replace("{BANNER}", "{BANNER.strip()}"),
            STAMP.replace("__doc__", "saved"),
            STAMP.replace("from ._version", "from foreign"),
        ):
            with self.subTest(stamp=stamp), self.assertRaises(ValueError):
                distribution.prepare(self.delegated(stamp=stamp), "loom")

    def test_banner_cannot_be_reexported_changed_or_read_as_data(self):
        for changes in (
            {"__init__": INIT + "from . import stamp"},
            {"__init__": INIT + "from . import cli"},
            {"__init__": INIT + "from .stamp import BANNER"},
            {"api": API + "from .stamp import BANNER\nprint(BANNER)"},
            {"api": API + "from . import stamp\nvalue = stamp.__doc__"},
            {"api": API + "import loom.stamp as stamp"},
            {"api": API + "def current(): return loom.cli.GUIDE"},
            {"cli": DELEGATED.replace("from .stamp import BANNER", "from other import BANNER")},
            {"cli": DELEGATED.replace("import BANNER", "import BANNER as copy")},
            {"cli": DELEGATED.replace("print(BANNER)", "return BANNER")},
            {"cli": DELEGATED.replace("print(GUIDE)", "save(GUIDE)")},
            {"cli": DELEGATED + "BANNER = other"},
            {"cli": DELEGATED + "def current(): return _RELEASE"},
            {"cli": DELEGATED.replace('"--vn"', "plugin()")},
            {"cli": DELEGATED.replace("version=_RELEASE", "version=_RELEASE, help=custom()")},
            {"cli": DELEGATED.replace('"--version-number"', '"--output"')},
            {"cli": DELEGATED.replace('action="version"', 'action="store"')},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                distribution.prepare(self.delegated(**changes), "loom")

    def test_nested_version_must_be_inert_and_in_a_package_initializer(self):
        for fixed in (
            FIXED.replace('"2.4.1"', "version()"),
            FIXED.replace('"2.4.1"', "f'{other}'"),
            FIXED.replace('"2.4.1"', "None"),
            FIXED + "__version__ = '3.0'",
            FIXED + "if __version__: load()",
            FIXED + "def current(): return __version__",
            FIXED + "del __version__",
        ):
            with self.subTest(fixed=fixed), self.assertRaises(ValueError):
                distribution.prepare(self.delegated(fixed=fixed), "loom")
        for changes in (
            {"api": API + "__version__ = '1.0'"},
            {"api": API + "from ._bundled.codec import __version__"},
            {"api": API + "def version(): return codec.__version__"},
            {"_bundled/codec/_decode": "__version__ = '1.0'"},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                distribution.prepare(self.delegated(**changes), "loom")

    def test_passive_display_keeps_the_existing_metadata_and_snapshot_contract(self):
        with (
            patch("ast.parse", side_effect=AssertionError("No host parsing")),
            patch("pathlib.Path.read_bytes", side_effect=AssertionError("No disk reads")),
            patch("importlib.import_module", side_effect=AssertionError("No checkout imports")),
            patch.object(subprocess, "run", wraps=subprocess.run) as reader,
        ):
            layer = distribution.prepare(self.source, "loom")
        reader.assert_called_once()
        args, kwargs = reader.call_args
        self.assertIn("-IBS", args[0])
        self.assertLessEqual(kwargs["timeout"], 3)
        self.assertEqual(
            set(json.loads(kwargs["input"])),
            {"loom", "loom.api", "loom.cli", "loom._version", "loom.options"},
        )
        self.assertIs(layer.snapshot.files, self.source.files)
        self.assertIs(layer.snapshot._texts, self.source._texts)
        info = layer.info()
        self.assertTrue(info["caveated"])
        self.assertEqual(info["version"], "0+unknown")
        self.assertEqual(info["added"], ["loom-0+unknown.dist-info/METADATA"])
        data = b"Metadata-Version: 2.1\nName: loom\nVersion: 0+unknown\n\n"
        self.assertEqual(info["metadata_sha256"], hashlib.sha256(data).hexdigest())
        self.assertEqual(
            info["digest"],
            distribution._identity(self.source.digest, info["added"][0], data, self.source.files),
        )
        distribution.verify(layer.snapshot, "loom")
        with self.assertRaises(ValueError):
            distribution.verify(
                replace(layer.snapshot, files=self.changed(cli=CLI + "# changed\n").files), "loom"
            )
        project = type("Project", (), {"base": self.source, "target": self.source, "support": None})()
        self.assertIn("--distribution-metadata loom", setup_guidance._metadata_action(project, "loom"))

    def test_simple_module_with_no_display_or_cli(self):
        for source in (
            VERSION,
            'from importlib.metadata import version\n__version__ = version("loom")',
            'import importlib.metadata\n__version__ = importlib.metadata.version("loom")',
            VERSION + '_RELEASE = f"v{__version__}"',
        ):
            with self.subTest(source=source):
                snap = self.changed(
                    __init__="from loom._version import __version__", _version=source, cli=""
                )
                distribution.prepare(snap, "loom")

    def test_only_unambiguous_direct_local_exports(self):
        for source in (
            "from ._version import __version__ as alias",
            "from ._version import __version__, other",
            "from ._version import *",
            "from . import _version",
            "from other._version import __version__",
            "if enabled:\n    from ._version import __version__",
            "from foreign import settings\n" + INIT.replace('"""Public surface."""', ""),
            INIT + "from .unknown import label",
            INIT + "from .api import render as __version__",
            INIT + "from .cli import HELP as text",
            INIT + "from ._version import __version__",
            INIT + "__version__ = 'other'",
            INIT + "runtime = __version__",
            INIT + "def check(): return __version__",
        ):
            with self.subTest(source=source), self.assertRaises(ValueError):
                distribution.prepare(self.changed(__init__=source), "loom")

    def test_decline_dynamic_or_version_dependent_setup(self):
        for source in (
            VERSION.replace('"loom"', "__name__"),
            VERSION.replace('"loom"', '"other"'),
            VERSION.replace("from importlib", "from fake"),
            VERSION.replace("metadata.version", "metadata.distribution"),
            VERSION.replace("__version__ =", "metadata = other\n__version__ ="),
            "import other\n" + VERSION,
            VERSION + "import other",
            VERSION + "__version__ = 'other'",
            VERSION + "conditional = __version__.startswith('1')",
            VERSION + "if __version__:\n    run()",
            VERSION + 'def read(): return metadata.version("other")',
            VERSION + '_RELEASE = f"{__version__!r}"',
            VERSION + '_RELEASE = f"{__version__:{width}}"',
            DISPLAY.replace("__file__", "config"),
            DISPLAY.replace('".so"', "variable"),
            DISPLAY.replace("if _BINARY", "if __version__"),
            DISPLAY.replace("'yes'", "plugin()"),
        ):
            with self.subTest(source=source), self.assertRaises(ValueError):
                distribution.prepare(self.changed(_version=source, cli=""), "loom")

    def test_other_modules_cannot_consume_or_rewrite_version_information(self):
        for usage in (
            "from ._version import __version__ as n",
            "from ._version import _RELEASE as text",
            "import loom._version as mod",
            "from . import _version",
            "from . import *",
            "import importlib.metadata",
            "from importlib import metadata as m",
            "from importlib.metadata import EntryPoints, version",
            "from importlib_metadata import entry_points",
            "from .cli import HELP",
            "return loom.__version__",
            "return getattr(loom, '__version__')",
            "return globals()['_RELEASE']",
            "return globals()[key]",
            "return '{0.__version__}'.format(loom)",
            "return __import__(module)",
            "return eval(expression)",
            "return build().format_help()",
            "return build().usage",
            "setattr(loom, key, value)",
            "return loom.cli.HELP",
            "loom.__version__ = 'other'",
        ):
            with self.subTest(usage=usage), self.assertRaises(ValueError):
                distribution.prepare(self.changed(api=API + "def extra():\n    " + usage), "loom")

    def test_display_is_not_a_general_escape_for_data(self):
        for source in (
            CLI + "def current(): return _RELEASE",
            CLI + "def usage(): return HELP",
            CLI + "other = HELP",
            CLI + "HELP = 'changed'",
            CLI + "print = save",
            CLI + "argparse = foreign",
            CLI + "argparse.ArgumentParser = foreign",
            CLI.replace("def show():", "def show(print):"),
            CLI.replace("def build():", "def build(argparse):"),
            CLI.replace("group.add_argument(", "group.add_argument = plugin\n    group.add_argument("),
            CLI.replace("print(HELP)", "save(HELP)"),
            CLI.replace("print(HELP)", "print(HELP, file=other)"),
            CLI.replace("usage=HELP", "description=HELP"),
            CLI.replace("usage=HELP", "usage=HELP, **options"),
            CLI.replace("usage=HELP", "usage=HELP, formatter_class=other"),
            CLI.replace("return parser", "return parser._actions[0].version"),
            CLI.replace("return parser", "return parser.format_usage()"),
            CLI.replace("return parser", "return inspect(parser)"),
            CLI.replace("return parser", "return group"),
            CLI.replace("return parser", "return getattr(parser, prop)"),
            CLI.replace("return parser", "copy = parser\n    return copy"),
            CLI.replace("version=_RELEASE", "version=_RELEASE, **options"),
            CLI.replace("group.add_argument(", "other.add_argument("),
            CLI.replace("group.add_argument(", "group = foreign\n    group.add_argument("),
            CLI.replace('action="version"', 'action="store"'),
            CLI.replace("Release {_RELEASE}", "Release {_RELEASE.upper()}"),
        ):
            with self.subTest(source=source), self.assertRaises(ValueError):
                distribution.prepare(self.changed(cli=source), "loom")

    def test_reject_incomplete_or_unmatched_package_sources(self):
        missing = self.source._texts.copy()
        missing.pop("src/loom/api.py")
        for snap in (
            replace(self.source, _texts=missing),
            replace(self.source, files=self.changed(_version=VERSION).files),
            replace(self.source, files={**self.source.files, "loom/extra.py": b"pass"}),
            replace(self.source, files={**self.source.files, "argparse.py": b"pass"}),
            replace(self.source, _stats={**self.source._stats, "truncated": True}),
        ):
            with self.subTest(snap=snap), self.assertRaises(ValueError):
                distribution.prepare(snap, "loom")
        with patch.object(distribution, "_PACKAGE_BYTES", 20), self.assertRaises(ValueError):
            distribution.prepare(self.source, "loom")
        for failure in (OSError("private"), subprocess.TimeoutExpired("worker", 2)):
            with patch.object(subprocess, "run", side_effect=failure), self.assertRaises(ValueError):
                distribution.prepare(self.source, "loom")

    def test_the_initializer_path_keeps_its_existing_sensitivity(self):
        direct = self.changed(__init__=VERSION, _version="", cli="")
        with self.assertRaises(ValueError):
            distribution.prepare(direct, "loom")


if __name__ == "__main__":
    unittest.main()

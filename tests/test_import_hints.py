"""Only synthetic snapshots. Import hints must never try the project or a package."""

from collections import Counter
from dataclasses import replace
import subprocess
import unittest
from unittest.mock import patch

from workbench import import_hints, index


def snapshot(sources, name="project"):
    raw = {path: value.encode() for path, value in sources.items()}
    skipped = Counter()
    plan = index._plan(name, {path: len(blob) for path, blob in raw.items()}, skipped)
    return index._snapshot(name, plan, raw, skipped)


class ImportHints(unittest.TestCase):
    def test_order_cycles_relative_and_absolute(self):
        project = snapshot(
            {
                "src/loom/__init__.py": "from . import spool\nimport sunshade\n",
                "src/loom/spool.py": "from loom import shuttle\nfrom bundle.color import tone\n",
                "src/loom/shuttle.py": "import loom.spool\nimport quill.core as nib\n",
                "src/loom/core/__init__.py": "from ..spool import thread\nimport cotton\n",
                "src/loom/core/run.py": "import bundle, weave\nfrom weave import draw\n",
                "src/unused.py": "import unrelated",
            }
        )
        self.assertEqual(
            import_hints.inspect(project, "loom.core.run"),
            [
                {"module": "quill", "path": "src/loom/shuttle.py", "line": 2},
                {"module": "bundle", "path": "src/loom/spool.py", "line": 2},
                {"module": "sunshade", "path": "src/loom/__init__.py", "line": 2},
                {"module": "cotton", "path": "src/loom/core/__init__.py", "line": 2},
                {"module": "weave", "path": "src/loom/core/run.py", "line": 1},
            ],
        )

    def test_top_level_only(self):
        project = snapshot(
            {
                "canvas.py": """import sys, pathlib, ast
from typing import TYPE_CHECKING
from .missing import value
from discarded import *
try:
    import optional
except ImportError:
    import fallback
if TYPE_CHECKING:
    import hint_only
if __name__ == '__main__':
    import main_only
class Level:
    import class_only
def lazy():
    import inside
importlib.import_module('dynamic')
# import in_comment
'from in_string import hello'
from required.paint import (
   green,
   blue,
)
"""
            }
        )
        self.assertEqual(
            import_hints.inspect(project, "canvas"),
            [
                {"module": "required", "path": "canvas.py", "line": 20},
            ],
        )

    def test_package_root_keeps_display_coordinates(self):
        project = snapshot(
            {"__init__.py": "from .spool import spin\n", "spool.py": "\ufeff# boom\r\nimport threadlib\n"},
            "loom",
        )
        self.assertEqual(
            import_hints.inspect(project, "loom"), [{"module": "threadlib", "path": "spool.py", "line": 2}]
        )
        self.assertEqual(project.source("spool.py", 2, 2), "import threadlib")

    def test_no_execution_no_source_reads_no_dynamic_lookup(self):
        project = snapshot({"app.py": "raise SystemExit(7)\nimport absent_here\n"})
        with (
            patch("pathlib.Path.read_bytes", side_effect=AssertionError("No source reads")),
            patch("importlib.import_module", side_effect=AssertionError("No import")),
        ):
            self.assertEqual(
                import_hints.inspect(project, "app"),
                [{"module": "absent_here", "path": "app.py", "line": 2}],
            )

    def test_overlaid_and_namespace_roots_are_present_but_never_examined(self):
        project = snapshot(
            {
                "src/loom/main.py": "import installed.sub, another, visible\nfrom .missing import nope",
                "src/loom/helper.py": "import irrelevant",
            }
        )
        project = replace(
            project,
            files={
                **project.files,
                "installed/sub.py": b"import transitive",
                "another.py": b"import also_absent",
            },
        )
        self.assertEqual(
            import_hints.inspect(project, "loom.main"),
            [{"module": "visible", "path": "src/loom/main.py", "line": 1}],
        )
        self.assertEqual(import_hints.inspect(project, "installed.sub"), [])

    def test_sensitive_names_and_content_stay_hidden(self):
        project = snapshot(
            {
                "canvas.py": "import credentials, service_account, abc_password, _private, public_colors\n",
                "secret.py": "import should_not_escape",
                "hidden.py": 'password = "example placeholder"\nimport unseen\n',
            }
        )
        self.assertEqual(
            import_hints.inspect(project, "canvas"),
            [{"module": "public_colors", "path": "canvas.py", "line": 1}],
        )
        self.assertEqual(import_hints.inspect(project, "secret"), [])
        self.assertEqual(import_hints.inspect(project, "hidden"), [])

    def test_bounds_and_conservative_failures(self):
        project = snapshot({"toolbox.py": "\n".join(f"import ghost{i}" for i in range(20))})
        self.assertEqual(
            [h["module"] for h in import_hints.inspect(project, "toolbox")], [f"ghost{i}" for i in range(6)]
        )
        with patch.object(import_hints, "_MAX_BYTES", 2):
            self.assertEqual(import_hints.inspect(project, "toolbox"), [])
        with patch.object(import_hints.subprocess, "run", side_effect=AssertionError):
            for value in ("", "a" * 513, "../toolbox", "toolbox.py", None):
                self.assertEqual(import_hints.inspect(project, value), [])
        for failure in [
            OSError(),
            subprocess.TimeoutExpired("worker", 1),
            subprocess.CalledProcessError(1, "worker"),
        ]:
            with patch.object(import_hints.subprocess, "run", side_effect=failure):
                self.assertEqual(import_hints.inspect(project, "toolbox"), [])

    def test_depth_limit_and_requested_module_priority(self):
        sources = {f"src/loom/a{i}.py": "import untouched" for i in range(90)}
        sources.update(
            {
                "src/loom/zz/link0.py": "from . import link1",
                "src/loom/zz/link1.py": "from . import link2",
                "src/loom/zz/link2.py": "from . import link3",
                "src/loom/zz/link3.py": "from . import link4",
                "src/loom/zz/link4.py": "from . import link5\nimport reached",
                "src/loom/zz/link5.py": "import too_far",
            }
        )
        project = snapshot(sources)
        self.assertEqual(
            import_hints.inspect(project, "loom.zz.link0"),
            [{"module": "reached", "path": "src/loom/zz/link4.py", "line": 2}],
        )

    def test_untrusted_output_may_never_supply_a_path(self):
        project = snapshot({"app.py": "import watercolor"})
        for data in (
            b"garbage",
            b"{}",
            b'{"paint":["/tmp/file",1]}',
            b'{"paint":["app",42]}',
            b'{"paint":["app",true]}',
            b'{"credentials":["app",1]}',
            b'{"abc":["app",1]}',
        ):
            with patch.object(
                import_hints.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, stdout=data)
            ):
                self.assertEqual(import_hints.inspect(project, "app"), [])


if __name__ == "__main__":
    unittest.main()

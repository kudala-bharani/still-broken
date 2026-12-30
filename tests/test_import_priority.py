"""Synthetic large packages exercise the bounded, read-only recovery path."""

from collections import Counter
from dataclasses import replace
import json
import subprocess
import unittest
from unittest.mock import patch

from workbench import import_hints, import_priority, index, probe_worker, projections, recovery, service


def snapshot(files):
    raw = {name: text.encode() for name, text in files.items()}
    skipped = Counter()
    plan = index._plan("project", {name: len(data) for name, data in raw.items()}, skipped)
    return index._snapshot("project", plan, {name: raw[name] for name in plan}, skipped)


def package(init="", api="", count=24):
    return {
        "src/loom/__init__.py": init,
        "src/loom/api.py": api,
        **{f"src/loom/part{i}.py": "" for i in range(count)},
    }


class ImportPriority(unittest.TestCase):
    def test_recovery_inspects_the_requested_module_before_a_busy_initializer(self):
        init = "from . import " + ", ".join(f"part{i}" for i in range(24))
        files = package(init, "from .output import render\ndef spin(): return render()")
        files["src/loom/output.py"] = "from palette import shade"
        source = snapshot(files)
        self.assertEqual(import_hints.inspect(source, "loom.api"), [])
        project = service.Project(source, None, False, "loom", "base", None)
        spec = {"module": "loom.api", "function": "spin", "args": [], "kwargs": {}}
        attempts = [{"status": "error", "detail": probe_worker.IMPORT}] * 2
        response = {"verdict": "inconclusive", "base": {"stable": False, "attempts": attempts}}
        with (
            patch("workbench.isolate.run", side_effect=AssertionError("No new probes")),
            patch("pathlib.Path.read_bytes", side_effect=AssertionError("No source reads")),
            patch("ast.parse", side_effect=AssertionError("No host parsing")),
            patch("importlib.import_module", side_effect=AssertionError("No project imports")),
        ):
            advice = recovery.explain(response, project, spec, projections)
        self.assertEqual(advice["views"], [])
        self.assertEqual(
            advice["issues"][0]["imports"],
            [{"module": "palette", "path": "src/loom/output.py", "line": 1}],
        )

    def test_direct_children_of_a_package_take_precedence_over_deep_files(self):
        files = package("from .zebra import stripe", count=0)
        files["src/loom/zebra.py"] = "import stripes"
        files.update({f"src/loom/a/part{i}.py": "import unrelated" for i in range(90)})
        source = snapshot(files)
        self.assertEqual(import_hints.inspect(source, "loom"), [])
        with patch.object(subprocess, "run", wraps=subprocess.run) as child:
            actual = import_priority.inspect(source, "loom")
        self.assertEqual(actual, [{"module": "stripes", "path": "src/loom/zebra.py", "line": 1}])
        child.assert_called_once()
        _, selected, _ = json.loads(child.call_args.kwargs["input"])
        self.assertLessEqual(len(selected), import_hints._MAX_FILES)
        self.assertLessEqual(
            sum(len(text.encode()) for _, text in selected.values()), import_hints._MAX_BYTES
        )

    def test_late_reachable_branch_keeps_direct_clues_and_ignores_lookalikes(self):
        init = "import missing\nfrom . import " + ", ".join(f"part{i}" for i in range(24))
        files = package(init)
        files["src/loom/part22.py"] = "from loom import part0\nimport missing, extra"
        files["src/loom/part21.py"] = '''"""An example.
import from_string
"""
# import from_comment
from ignored import *
if optional:
    import conditional
try:
    import fallback
except ImportError:
    pass
'''
        files["src/loom/unreachable.py"] = "import elsewhere"
        source = snapshot(files)
        existing = import_hints.inspect(source, "loom")
        self.assertEqual(existing, [{"module": "missing", "path": "src/loom/__init__.py", "line": 1}])
        self.assertEqual(
            import_priority.inspect(source, "loom"),
            [*existing, {"module": "extra", "path": "src/loom/part22.py", "line": 2}],
        )

    def test_omits_sensitive_names_and_excludes_wheel_only_sources(self):
        source = snapshot(package(api="import private_key, credentials, _private, visible, extra_package"))
        overlay = replace(source, files={**source.files, "extra_package.py": b"import never_inspect"})
        self.assertEqual(
            import_priority.inspect(overlay, "loom.api"),
            [{"module": "visible", "path": "src/loom/api.py", "line": 1}],
        )
        self.assertEqual(import_priority.inspect(overlay, "extra_package"), [])
        mismatch = replace(source, files={**source.files, "loom/api.py": b"import changed"})
        self.assertEqual(import_priority.inspect(mismatch, "loom.api"), [])

    def test_graph_limits_and_source_order(self):
        init = "from . import " + ", ".join(f"part{i}" for i in range(24))
        crowded = package(init)
        for i in range(24):
            crowded[f"src/loom/part{i}.py"] = "import first" if i < 16 else "import too_late"
        hints = import_priority.inspect(snapshot(crowded), "loom")
        self.assertEqual([r["module"] for r in hints], ["first"])
        excessive = "import os\n" * import_hints._MAX_EDGES + "import beyond_limit"
        self.assertEqual(import_priority.inspect(snapshot(package(api=excessive)), "loom.api"), [])
        chain = package(api="from . import part0")
        for i in range(4):
            chain[f"src/loom/part{i}.py"] = f"from . import part{i + 1}"
        chain["src/loom/part3.py"] += "\nimport reached"
        chain["src/loom/part4.py"] = "import too_deep"
        hints = import_priority.inspect(snapshot(chain), "loom.api")
        self.assertEqual([r["module"] for r in hints], ["reached"])
        many = snapshot(package(api="\n".join(f"import mod{i}" for i in range(20))))
        hints = import_priority.inspect(many, "loom.api")
        self.assertEqual([r["module"] for r in hints], [f"mod{i}" for i in range(6)])

    def test_only_verified_coordinates_can_reach_the_ui(self):
        source = snapshot(package(api="import palette"))
        for output in (
            b"garbage",
            b'{"palette":["/tmp/file",1]}',
            b'{"palette":["loom.api",true]}',
            b'{"palette":["loom.api",300]}',
            b'{"invented":["loom.api",1]}',
            b'{"credentials":["loom.api",1]}',
            b"x" * (64 * 1024 + 1),
        ):
            with patch.object(
                subprocess, "run", return_value=subprocess.CompletedProcess([], 0, stdout=output)
            ):
                self.assertEqual(import_priority.inspect(source, "loom.api"), [])
        with patch.object(subprocess, "run", side_effect=subprocess.TimeoutExpired("parser", 2)):
            self.assertEqual(import_priority.inspect(source, "loom.api"), [])
        with patch.object(subprocess, "run", side_effect=AssertionError("Do not launch the parser")):
            for value in ("", "../loom", "loom.py", None, "x" * 513):
                self.assertEqual(import_priority.inspect(source, value), [])
            with patch.object(import_hints, "_MAX_INPUT", 1):
                self.assertEqual(import_priority.inspect(source, "loom.api"), [])

    def test_small_packages_keep_the_original_traversal_order(self):
        files = package("from . import api\nimport thread", "from shade import blue", count=0)
        source = snapshot(files)
        self.assertEqual(
            import_priority.inspect(source, "loom.api"), import_hints.inspect(source, "loom.api")
        )

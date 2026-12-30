"""Before execution, advise on setup without mutating the approval or the check."""

from collections import Counter
from dataclasses import replace
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from benchmarks.grounding import readiness_audit
from tests.test_setup_guidance import NESTED, VERSIONED, snapshot, project
from workbench import import_priority, isolate, readiness, service


class PreviewSetup(unittest.TestCase):
    def setUp(self):
        self.now = 0
        self.enterContext(patch.object(isolate, "available", return_value={"available": False}))
        self.enterContext(
            patch.object(isolate, "run", side_effect=AssertionError("Do not run project code"))
        )
        self.enterContext(patch.object(service, "execute", side_effect=AssertionError("No experiment")))
        self.base = snapshot({"rates.py": "from helper import factor\ndef price(x): return factor*x"})
        self.target = snapshot(
            {
                "rates.py": "from helper import factor\ndef price(x): return x*factor",
                "helper.py": "factor=3",
            }
        )
        self.app = self.session(project(self.base, self.target))

    def session(self, item):
        app = service.Service(item, with_model=False, clock=lambda: self.now)
        self.addCleanup(app.close)
        return app

    def preview(self, value="21"):
        return self.app.dispatch(dict(op="prepare", call="rates.price(7)", kind="value", literal=value))

    def clues(self, ticket):
        return self.app.dispatch(dict(op="setup", ticket=ticket))["items"]

    def test_setup_uses_fixed_source_and_never_consumes_approval(self):
        preview = self.preview()
        token = preview["ticket"]
        before = dict(self.app._tickets)
        with (
            patch.object(Path, "read_bytes", side_effect=AssertionError("No new file reads")),
            patch("ast.parse", side_effect=AssertionError("No parsing in server")),
            patch("importlib.import_module", side_effect=AssertionError("No imports")),
        ):
            (found,) = self.clues(token)
        self.assertEqual(found["side"], "base")
        self.assertEqual(found["kind"], "dependency")
        self.assertIn("rates.py:1 imports helper", found["text"])
        self.assertNotIn("factor", json.dumps(found))
        self.assertEqual(before, dict(self.app._tickets))
        with self.assertRaisesRegex(ValueError, "approve"):
            self.app.dispatch(dict(op="check", ticket=token, approved=False))
        self.assertEqual(self.app.dispatch(dict(op="activity"))["totals"]["submitted"], 0)

    def test_cache_is_per_project_and_mutations_do_not_escape(self):
        with patch.object(import_priority, "inspect", wraps=import_priority.inspect) as reader:
            token = self.preview()["ticket"]
            first = self.clues(token)
            first[0]["text"] = "changed"
            again = self.clues(self.preview("42")["ticket"])
            self.assertNotIn("changed", str(again))
            self.assertEqual(reader.call_count, 2)
            other = self.session(project(self.target))
            with self.assertRaisesRegex(ValueError, "expired"):
                other.dispatch(dict(op="setup", ticket=token))
            valid = other.dispatch(dict(op="prepare", call="rates.price(7)", kind="observe"))
            self.assertEqual(other.dispatch(dict(op="setup", ticket=valid["ticket"]))["items"], [])
            self.assertEqual(reader.call_count, 3)

    def test_expiry_clear_and_no_untrusted_inputs(self):
        token = self.preview()["ticket"]
        with patch.object(
            import_priority, "inspect", side_effect=AssertionError("No request should inspect")
        ):
            for bad in [None, [], True, "unknown"]:
                with self.assertRaisesRegex(ValueError, "expired"):
                    self.clues(bad)
            for field in ["approved", "module", "path", "call", "receipt"]:
                with self.assertRaisesRegex(ValueError, "Unexpected"):
                    self.app.dispatch({"op": "setup", "ticket": token, field: "override"})
            self.now = service.PREVIEW_TTL
            with self.assertRaisesRegex(ValueError, "expired"):
                self.clues(token)
            token = self.preview()["ticket"]
            self.app.dispatch(dict(op="clear"))
            with self.assertRaisesRegex(ValueError, "expired"):
                self.clues(token)

    def test_same_sources_merges_hints_and_distinguishes_extra_tables(self):
        both = project(self.base, self.base)
        notices = readiness.inspect(both, "rates")
        self.assertEqual(
            [(side, kind) for side, kind, _ in notices], [("both", "dependency"), ("both", "identical")]
        )
        tables = replace(both, table_data={"base": {"map.py": b"{}"}})
        self.assertEqual(
            [(s, k) for s, k, _ in readiness.inspect(tables, "rates")], [("both", "dependency")]
        )

    def test_known_reports_and_earlier_import_failures(self):
        data = readiness_audit.audit()
        total = data["G"] + data["H"] + data["I"] + data["J"]
        self.assertEqual(
            total,
            Counter(
                calls=67, import_failed=30, warned=28, overlap=28, stable=35, stable_warned=0, same_files=1
            ),
        )

    def test_identical_source_and_wrong_side_are_not_import_detections(self):
        first = dict(case="test", stable=[False, True], receipt="record")
        labels = {"record": ["import", None]}
        for clues in ([["identical"], ["identical"]], [[], ["dependency"]]):
            counts = readiness_audit.summarize([first], labels, {"test": clues})
            self.assertEqual(counts["overlap"], 0)
        with self.assertRaises(ValueError):
            readiness_audit.summarize([first], labels, {"test": [["generated"], []]})
        with self.assertRaises(ValueError):
            readiness_audit.summarize([first], labels, {})

    def test_ambiguous_and_optional_imports_are_not_setup_warnings(self):
        item = snapshot(
            {
                "rates.py": "try:\n import helper\nexcept ImportError:\n helper = None\ndef price(x): return x"
            }
        )
        self.assertEqual(readiness.inspect(project(item), "rates"), ())

    def test_version_module_root_and_active_support(self):
        versioned = project(snapshot(VERSIONED))
        self.assertEqual(
            [c[1] for c in readiness.inspect(versioned, "loom.api")], ["dependency", "metadata"]
        )
        enabled = replace(versioned, support={"base": {"distribution": "loom"}})
        self.assertEqual([c[1] for c in readiness.inspect(enabled, "loom.api")], ["dependency"])
        nested = readiness.inspect(project(snapshot(NESTED)), "src.loom.api")
        self.assertEqual([c[1] for c in nested], ["root"])
        self.assertIn("src/loom", nested[0][-1])
        old = snapshot(
            {
                "loom/__init__.py": "from .version import version as __version__",
                "loom/api.py": "def spin(): return 1",
            }
        )
        self.assertEqual(readiness.inspect(project(old), "loom.api")[0][1], "module")

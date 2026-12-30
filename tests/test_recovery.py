"""A human reviews every new observation. An unmeasurable check keeps its own verdict."""

from collections import Counter
import os
import unittest
from unittest.mock import patch

from workbench import contract, index, probe_worker, projections, recovery, service


def sample(source):
    raw = {"loom.py": source.encode()}
    counts = Counter()
    plan = index._plan("loom", {"loom.py": len(raw["loom.py"])}, counts)
    return index._snapshot("loom", plan, raw, counts)


def failed(detail):
    return {"stable": False, "attempts": [{"status": "error", "detail": detail}] * 2}


class Recovery(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        plain = "class Item:\n    def __init__(self, code):\n        self.code = code\n"
        before = sample(plain)
        after = sample("import new_dependency\n" + plain)
        cls.project = service.Project(before, before, False, "loom", "one", "two")
        cls.missing = service.Project(before, after, False, "loom", "one", "two")
        cls.catalog = contract.Catalog(before)
        cls.spec = projections.parse_call("loom.Item('thread')", cls.catalog)
        cls.expectation = {"status": "ok", "value": "thread"}

    def guidance(self, first, second, *, project=None, **kwargs):
        report = {"verdict": "inconclusive", "base": first, "target": second, **kwargs}
        return recovery.explain(report, project or self.project, self.spec, projections)

    def test_advice_is_not_a_retry(self):
        data = {
            "verdict": "inconclusive",
            "receipt": {"sha256": "initial"},
            "base": failed(probe_worker.UNSUPPORTED),
            "target": failed(probe_worker.UNSUPPORTED),
        }
        with patch.object(service.checks, "run", return_value=data) as worker:
            original = service.execute(self.project, self.spec, self.expectation)
            worker.assert_called_once_with(
                self.project.base, self.project.target, self.spec, self.expectation
            )
        self.assertEqual(original["receipt"], {"sha256": "initial"})
        self.assertEqual(original["verdict"], "inconclusive")
        views = original["guidance"]["views"]
        self.assertEqual(views[0]["call"], "type(loom.Item('thread')).__name__")
        self.assertEqual(len({v["call"] for v in views}), len(views))
        for option in views:
            self.assertEqual(set(option), {"label", "call", "detail"})
            spec = projections.parse_call(option["call"], self.catalog)
            rendered, _, artifact = projections.describe(spec, self.catalog)
            self.assertEqual(rendered, option["call"])
            self.assertIsNone(artifact)

    def test_import_conflict_takes_priority(self):
        guidance = self.guidance(
            failed(probe_worker.UNSUPPORTED), failed(probe_worker.IMPORT), project=self.missing
        )
        self.assertEqual(guidance["views"], [])
        self.assertEqual(
            guidance["issues"][1],
            {
                "kind": "import",
                "side": "target",
                "imports": [{"module": "new_dependency", "path": "loom.py", "line": 1}],
            },
        )

    def test_independent_diagnostics(self):
        ready = {"stable": True}
        for detail, kind in (
            (probe_worker.SYMBOL, "signature"),
            (probe_worker.RUNTIME, "runtime"),
            (probe_worker.ARGUMENTS, "signature"),
            (probe_worker.UNAVAILABLE, "other"),
        ):
            row = self.guidance(failed(detail), ready)
            self.assertEqual(row, {"issues": [{"side": "base", "kind": kind, "imports": []}], "views": []})
        row = self.guidance(
            {"stable": False, "attempts": [{"status": "ok"}, {"status": "exception"}]},
            ready,
            test={"replays": {"target": {"result": "inconclusive"}}},
        )
        self.assertEqual([r["kind"] for r in row["issues"]], ["unstable", "replay"])
        self.assertEqual(row["views"], [])
        self.assertIsNone(recovery.explain({"verdict": "unchanged"}, self.project, self.spec, projections))

    def test_failure_to_diagnose_cannot_replace_a_measurement(self):
        data = {"verdict": "inconclusive", "receipt": {"sha256": "initial"}}
        with (
            patch.object(service.checks, "run", return_value=data),
            patch.object(recovery, "explain", side_effect=ValueError("parse failed")),
        ):
            self.assertIs(service.execute(self.project, self.spec, None), data)

    @unittest.skipUnless(
        os.getenv("STILLBROKEN_TEST_BOX") in ("macos", "docker", "podman"), "Choose an isolated runner"
    )
    def test_real_distinct_approvals_and_receipts(self):
        opts = {"backend": os.environ["STILLBROKEN_TEST_BOX"]}
        initial = service.execute(self.project, self.spec, self.expectation, **opts)
        self.assertEqual(initial["verdict"], "inconclusive")
        call = initial["guidance"]["views"][0]["call"]
        spec = projections.parse_call(call, self.catalog)
        second = service.execute(self.project, spec, None, **opts)
        self.assertEqual(second["verdict"], "unchanged")
        self.assertEqual(second["base"]["attempts"][0]["value"], "Item")
        self.assertNotIn("guidance", second)
        self.assertNotEqual(second["receipt"]["sha256"], initial["receipt"]["sha256"])
        self.assertEqual(
            service.inspect_receipt(self.project, initial["receipt"]), (self.spec, self.expectation)
        )
        self.assertEqual(service.inspect_receipt(self.project, second["receipt"]), (spec, None))
        missing = service.execute(self.missing, self.spec, None, **opts)
        self.assertEqual(missing["guidance"]["issues"][1]["kind"], "import")
        self.assertFalse(missing["guidance"]["views"])

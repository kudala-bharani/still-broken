"""File discovery is separate from directly invoking a test method."""

from contextlib import redirect_stderr, redirect_stdout
from hashlib import sha256
import io
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from scripts import verify_discovery as discovery


def example(body):
    code = (
        "import unittest\nclass RegressionTest(unittest.TestCase):\n"
        "    def test_reported_behavior(self):\n        " + body + "\n"
    )
    digest = sha256(code.encode()).hexdigest()
    return {"source": code, "sha256": digest, "filename": "test_regression_" + digest[:12] + ".py"}


class DiscoveryTests(unittest.TestCase):
    def test_offline_audit_keeps_binding_to_receipts_without_importing_snapshots(self):
        output = io.StringIO()
        with (
            patch.object(discovery.replay_prediction, "load", side_effect=AssertionError),
            patch.object(discovery.isolate, "run", side_effect=AssertionError),
            redirect_stdout(output),
        ):
            self.assertEqual(discovery.main(["--json"]), 0)
        rows = {r["case"]: r for r in json.loads(output.getvalue())["records"]}
        self.assertEqual(rows["G01"]["before"], "failure AssertionError")
        self.assertEqual(rows["G03"]["before"], "error IndexError")
        self.assertEqual(rows["G11"]["before"], "error ParseError")
        self.assertEqual(set(rows), set(discovery.verified_drafts.entries()))

    def test_digest_alone_cannot_substitute_an_unrelated_failure(self):
        with TemporaryDirectory() as folder:
            report = json.loads(discovery.RECORDS.read_text())
            report["records"][0]["before"] = "error ModuleNotFoundError"
            path = Path(folder) / "edited.json"
            path.write_text(json.dumps(report))
            with (
                patch.object(discovery, "RECORDS", path),
                patch.object(discovery, "SHA256", sha256(path.read_bytes()).hexdigest()),
                self.assertRaisesRegex(ValueError, "changed"),
            ):
                discovery.audit(discovery.verified_drafts.entries())

    def test_isolation_is_mandatory_and_does_not_fall_back(self):
        with (
            patch.object(discovery.isolate, "available", return_value={"available": False}),
            patch.object(discovery.replay_prediction, "load", side_effect=AssertionError),
            redirect_stderr(io.StringIO()),
        ):
            self.assertEqual(discovery.main(["--run", "G02"]), 1)

    def test_reject_import_collision_or_rewritten_export_before_execution(self):
        test = example("pass")
        with patch.object(discovery.isolate, "run", side_effect=AssertionError):
            for path in (
                "Exported_Checks/old.py",
                test["filename"],
                test["filename"][:-3] + "/__init__.py",
                discovery.MODULE + ".py",
            ):
                with self.subTest(path=path), self.assertRaisesRegex(ValueError, "Reserved"):
                    discovery._run(SimpleNamespace(files={path: b""}), test, "macos")
            for field, value in (("filename", "test_regression_000000000000.py"), ("source", "changed")):
                with self.subTest(field=field), self.assertRaisesRegex(ValueError, "changed"):
                    discovery._run(SimpleNamespace(files={}), {**test, field: value}, "macos")

    def test_different_kind_of_failure_cannot_count(self):
        entry = discovery.verified_drafts.entries()["G03"]
        project = SimpleNamespace(base={}, target={}, replay={"draft": {"test": entry["test"]}})
        with (
            patch.object(discovery.replay_prediction, "load", return_value=project),
            patch.object(discovery, "_run", side_effect=("error TypeError", "pass")),
            self.assertRaisesRegex(ValueError, "differed"),
        ):
            discovery.measure("G03", entry, "macos")


@unittest.skipUnless(
    os.getenv("STILLBROKEN_TEST_BOX") in {"macos", "docker", "podman"}, "Choose an isolated runner"
)
class RealDiscovery(unittest.TestCase):
    def test_only_the_named_export_may_be_discovered(self):
        backend = os.environ["STILLBROKEN_TEST_BOX"]
        snapshot = SimpleNamespace(files={"test_unrelated.py": b"raise RuntimeError()\n"})
        for body, result in [
            ("pass", "pass"),
            ("self.fail()", "failure AssertionError"),
            ("raise IndexError()", "error IndexError"),
        ]:
            with self.subTest(body=body):
                self.assertEqual(discovery._run(snapshot, example(body), backend), result)

    def test_empty_suite_duplicate_tests_loader_error_and_skip_do_not_count(self):
        backend = os.environ["STILLBROKEN_TEST_BOX"]
        bodies = [
            "self.skipTest('skip')",
            "pass\n    def test_duplicate(self): pass",
            "pass\nraise ImportError()",
            "pass\ndel RegressionTest",
            "pass\nRegressionTest.test_wrong=RegressionTest.test_reported_behavior\ndel RegressionTest.test_reported_behavior",
        ]
        for body in bodies:
            with self.subTest(body=body), self.assertRaisesRegex(ValueError, "exactly one"):
                discovery._run(SimpleNamespace(files={}), example(body), backend)

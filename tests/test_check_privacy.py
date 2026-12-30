"""Synthetic markers and test doubles only. No checkout code or model is run."""

from collections import Counter
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
from io import StringIO
import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from workbench import __main__ as cli
from workbench import contract, experiment, index, service
from workbench.jobs import ACTIVE

MARKER = "gh" + "p_" + "x" * 34
ESCAPED = r"'\x67" + MARKER[1:] + "'"
ENCODED = {"$kind": "bytes", "hex": MARKER.encode().hex()}
SAFE = {"module": "unit", "function": "echo", "args": ["example"], "kwargs": {}}
PRIVATE = {**SAFE, "args": [ENCODED]}


def observed(value):
    return {"status": "ok", "value": value, "backend": "macos", "duration_ms": 1}


class CheckPrivacy(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        stats = Counter()
        data = b"def echo(value=None, **options): return value"
        plan = index._plan("unit", {"unit.py": len(data)}, stats)
        base = index._snapshot("unit", plan, {"unit.py": data}, stats)
        cls.project = service.Project(base, None, False, "unit", "Base", None)

    def setUp(self):
        self.enterContext(patch.object(service.isolate, "available", return_value={"available": True}))
        self.worker = self.enterContext(
            patch.object(service.isolate, "run", return_value=observed("sample"))
        )
        self.app = service.Service(self.project, with_model=False)
        self.addCleanup(self.app.close)

    def receipt(self, spec=SAFE, value="sample"):
        side = experiment.summarize([observed(value)] * experiment.REPEATS, None)
        return experiment._receipt(spec, None, [("base", self.project.base, side)], None, "observed")

    def test_editor_checks_raw_and_canonical_literals_before_issuing_a_ticket(self):
        for call in (
            f"unit.echo('{MARKER}')",
            f"unit.echo({ESCAPED})",
            "unit.echo('\\n" + MARKER + "')",
            f"type(unit.echo({ESCAPED})).__name__",
            "unit.echo('ghp_' " + repr("x" * 34) + ")",
            "unit.echo(password='example-value')",
            "unit.echo({'api_key': 'example-value'})",
            "unit.echo({'password': 'demo!@example'})",
            "unit.echo('safe') # authorization: Bearer sample-value",
        ):
            with self.assertRaisesRegex(ValueError, "credentials") as error:
                self.app.dispatch({"op": "prepare", "call": call, "kind": "observe"})
            self.assertNotIn(MARKER, str(error.exception))
        for literal in (ESCAPED, "b" + ESCAPED, "{'client_secret': b'example-value'}", repr([MARKER])):
            with self.assertRaisesRegex(ValueError, "credentials"):
                self.app.dispatch(
                    {"op": "prepare", "call": "unit.echo(1)", "kind": "value", "literal": literal}
                )
        self.assertFalse(self.app._tickets)
        self.worker.assert_not_called()

    def test_service_boundaries_recheck_decoded_inputs_before_execution(self):
        for spec, expected in [
            (PRIVATE, None),
            (SAFE, {"status": "ok", "value": {"$kind": "bytes", "hex": "00" + ENCODED["hex"]}}),
            (SAFE, {"status": "ok", "value": {"$kind": "tuple", "items": [ENCODED]}}),
            (SAFE, {"status": "exception", "exception": MARKER}),
            ({**SAFE, "kwargs": {"access_token": "example-value"}}, None),
        ]:
            with self.assertRaisesRegex(ValueError, "credentials"):
                service.draft(self.app.catalog, spec, expected)
            with self.assertRaisesRegex(ValueError, "credentials"):
                service.execute(self.project, spec, expected)
        self.worker.assert_not_called()

    def test_previously_valid_receipts_are_checked_after_decoding(self):
        proof = self.receipt()
        expected = {"status": "ok", "value": ENCODED}
        # Construct a historical test with the pinned runner and synthetic observations.
        prior = service.checks.run(self.project.base, None, SAFE, expected)["receipt"]
        self.worker.reset_mock()
        for item in [self.receipt(PRIVATE), self.receipt(value=ENCODED), prior]:
            with self.assertRaisesRegex(ValueError, "credentials"):
                service.inspect_receipt(self.project, item)
            with self.assertRaisesRegex(ValueError, "credentials"):
                self.app.dispatch({"op": "prepare", "receipt": json.dumps(item)})
        project = replace(self.project, support={"base": {"caveated": True}})
        wrapped = {
            "schema": "still-broken.exploratory/1",
            "compatibility": project.caveat,
            "measurement": prior,
        }
        with self.assertRaisesRegex(ValueError, "credentials"):
            service.inspect_receipt(project, {**wrapped, "sha256": contract.fingerprint(wrapped)})
        self.assertEqual(service.inspect_receipt(self.project, proof), (SAFE, None))
        self.assertFalse(self.app._tickets)
        self.worker.assert_not_called()

    def test_measurements_do_not_expose_sensitive_attempts(self):
        for attempts in ([observed(ENCODED)] * 2, [observed("sample"), observed(MARKER)]):
            self.worker.side_effect = attempts
            with self.assertRaisesRegex(ValueError, "credentials"):
                service.execute(self.project, SAFE, None)

    def test_cli_declines_without_printing_markers_or_writing_exports(self):
        self.enterContext(patch.object(service, "open_project", return_value=self.project))
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        saved = root / "prior.json"
        saved.write_text(json.dumps(self.receipt(PRIVATE)))
        export = root / "export.json"
        for arguments in (
            ["check", "--call", f"unit.echo('{MARKER}')", "--receipt", str(export)],
            ["check", "--call", "unit.echo('x')", "--want", ESCAPED, "--receipt", str(export)],
            ["verify", str(saved)],
            ["verify", str(saved), "--run"],
        ):
            out, err = StringIO(), StringIO()
            with (
                patch.object(cli.sys, "argv", ["workbench", *arguments]),
                redirect_stderr(err),
                redirect_stdout(out),
            ):
                with self.assertRaises(SystemExit) as exit_status:
                    cli.main()
            self.assertEqual(exit_status.exception.code, 2)
            self.assertIn("credentials", err.getvalue())
            self.assertNotIn(MARKER, err.getvalue())
            self.assertNotIn(ENCODED["hex"], err.getvalue())
            self.assertEqual(out.getvalue(), "")
            self.assertFalse(export.exists())
        self.worker.assert_not_called()

    def test_activity_retains_original_digest_even_when_new_result_differs(self):
        original = self.receipt()
        for new_value in ("sample", "changed"):
            self.worker.return_value = observed(new_value)
            preview = self.app.dispatch({"op": "prepare", "receipt": json.dumps(original)})
            job = self.app.dispatch({"op": "check", "ticket": preview["ticket"], "approved": True})
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                recent = self.app.dispatch({"op": "activity"})["recent"][0]
                if recent["state"] not in ACTIVE:
                    break
                time.sleep(0.003)
            self.assertEqual(recent["id"], job["id"])
            self.assertEqual(recent["state"], "done")
            restored = self.app.dispatch({"op": "job", "id": recent["id"]})["result"]
            self.assertEqual(restored["replay_sha256"], original["sha256"])
            self.assertEqual(restored["replayed"], new_value == "sample")
            self.assertEqual(restored["receipt"]["sha256"] == original["sha256"], restored["replayed"])

    def test_safe_types_and_short_key_examples_survive(self):
        preview = self.app.dispatch(
            {
                "op": "prepare",
                "call": "unit.echo({'password': 'tiny'})",
                "kind": "value",
                "literal": "(b'test', 3)",
            }
        )
        self.assertEqual(preview["literal"], "(b'test', 3)")
        self.assertIn("ticket", preview)
        self.worker.assert_not_called()

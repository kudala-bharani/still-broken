"""Exercise the same entry point as python -m stillbroken with isolated streams."""

from __future__ import annotations

from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from stillbroken import __main__ as cli, review
from stillbroken.examples import EXAMPLES
from stillbroken.runner._pins import wheel_dir


class CommandLineTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(review, "available", return_value=False))

    def invoke(self, *args, stdin="", expected=0):
        out, err = StringIO(), StringIO()
        with (
            patch.object(sys, "argv", ["stillbroken", *args]),
            patch.object(sys, "stdin", StringIO(stdin)),
            redirect_stdout(out),
            redirect_stderr(err),
        ):
            try:
                status = cli.main()
            except SystemExit as exc:
                status = exc.code
        self.assertEqual(status, expected, err.getvalue())
        if expected == 2:
            self.assertEqual(out.getvalue(), "")
            self.assertIn("error:", err.getvalue())
            self.assertNotIn("Traceback", err.getvalue())
            return None
        self.assertEqual(err.getvalue(), "")
        return json.loads(out.getvalue()) if out.getvalue() else None

    def test_serve_validates_the_port_and_requires_opt_in_for_browser(self):
        with patch.object(cli, "serve") as serve:
            for value in ("-1", "65536", "invalid"):
                self.invoke("serve", "--port", value, expected=2)
            serve.assert_not_called()
            self.invoke("serve")
            serve.assert_called_once_with(8477, launch=False)
            self.invoke("serve", "--port", "0", "--open")
            serve.assert_called_with(0, launch=True)

    def test_catalog_and_stdin_are_machine_readable(self):
        data = self.invoke("catalog")
        self.assertIn("click-typed-flag", {item["id"] for item in data["catalog"]})
        default = data["planner"]["default"]
        self.assertIn(default, ("local", "guard"))
        body = next(item["body"] for item in EXAMPLES if item["id"] == "click-flag")
        for options, mode in (
            ([], default),
            (["--mode", "local"], "local"),
            (["--mode", "rules"], "rules"),
        ):
            with self.subTest(options=options):
                result = self.invoke("plan", "--package", "click", *options, stdin=body)
                self.assertEqual(result["mode"], mode)
                self.assertEqual(result["probe_id"], "click-typed-flag")
                self.assertEqual(result["reported_version"], "8.2.0")
                self.assertTrue(all(quote in body for quote in result["evidence"]))

    def test_test_search_is_stdin_only_with_one_selected_source(self):
        flags = ("related", "--package", "click")
        result = self.invoke(*flags, "--title", "shell completion", "--method", "keyword")
        self.assertEqual(set(result["results"]), {"keyword"})
        self.assertTrue(result["results"]["keyword"])
        for args in ((), ("--project", "."), ("--method", "unknown")):
            self.invoke(*flags, *args, expected=2)
        result = self.invoke("related", "--project", "tests", stdin="Checkout export")
        self.assertEqual(result["package"], "project")
        self.assertIsNone(result["results"]["keyword"][0]["url"])
        self.invoke("related", "--project", "not-a-real-folder", stdin="export checkout", expected=2)

    def test_plan_rejects_unavailable_modes_unknown_packages_and_oversized_input(self):
        with patch.object(review, "device_plan") as device:
            for options in (("--package", "unknown"), ("--mode", "llm"), ("--mode", "device")):
                self.invoke("plan", *options, stdin="Click flags", expected=2)
            device.assert_not_called()
        self.invoke("plan", expected=2)
        self.invoke("plan", stdin="x" * 32_001, expected=2)

    def test_run_rejects_malformed_parameters_and_release_selections(self):
        self.invoke("run", "unknown-probe", expected=2)
        for args in (
            ("--params", '{"typed":true,"typed":false}'),
            ("--params", '{"typed":NaN}'),
            ("--params", "{"),
            ("--params", "[]"),
            ("--params", '{"typed":1}'),
            ("--params", '{"code":"invalid"}'),
            ("--versions",),
            ("--versions", "8.2.0", "8.2.0"),
            ("--versions", "latest"),
            ("--reported", "v8.2.1"),
            ("--target-python", "invalid"),
        ):
            with self.subTest(args=args):
                self.invoke("run", "click-typed-flag", *args, expected=2)

    def test_unavailable_wheels_return_one_and_preserve_diagnostics_as_json(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, STILLBROKEN_WHEELS=folder):
            data = self.invoke("run", "click-typed-flag", "--versions", "8.2.0", "8.2.1", expected=1)
            file = Path(folder) / "failed.json"
            file.write_text(json.dumps(data), encoding="utf-8")
            result = self.invoke("replay", str(file), expected=1)
            self.assertTrue(result["matches"])
            self.assertFalse(result["complete"])
            file.write_text('{"schema":1,' + json.dumps(data)[1:], encoding="utf-8")
            self.invoke("replay", str(file), expected=2)
        self.assertEqual(data["decision"]["code"], "inconclusive")
        self.assertIsNone(data["decision"]["candidate"])
        for row in data["matrix"]["releases"]:
            self.assertEqual(row["status"], "error")
            self.assertTrue(row["error"])

    def test_invalid_exports_are_usage_errors(self):
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / "report.json"
            self.invoke("replay", str(file), expected=2)
            for payload in (b"\xff", b"invalid", b'{"schema":2}', b'{"schema":1}', b" " * 2_000_001):
                with self.subTest(size=len(payload)):
                    file.write_bytes(payload)
                    self.invoke("replay", str(file), expected=2)

    @unittest.skipUnless(wheel_dir().exists(), "Fetch the pinned releases for live CLI replay.")
    def test_a_reproduced_failure_is_a_successful_run_and_replay_reports_drift(self):
        data = self.invoke(
            "run",
            "click-typed-flag",
            "--params",
            '{"name":"version"}',
            "--versions",
            "8.2.0",
            "8.2.1",
            "--reported",
            "8.2.0",
            "--target-python",
            "3.10",
        )
        self.assertEqual([r["status"] for r in data["matrix"]["releases"]], ["fail", "pass"])
        self.assertEqual(data["decision"]["target_python"], "3.10")
        self.assertEqual(data["decision"]["candidate"], "8.2.1")
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / "report.json"
            file.write_text(json.dumps(data), encoding="utf-8")
            replay = self.invoke("replay", str(file))
            self.assertTrue(replay["matches"])
            self.assertTrue(replay["complete"])
            self.assertEqual(replay["fingerprint"], data["fingerprint"])
            data["decision"]["candidate"] = "8.2.0"
            file.write_text(json.dumps(data), encoding="utf-8")
            replay = self.invoke("replay", str(file), expected=1)
            self.assertFalse(replay["matches"])
            self.assertEqual(replay["decision"]["candidate"], "8.2.1")
            data["matrix"]["releases"][0]["checks"][0]["observed"] = "edited"
            file.write_text(json.dumps(data), encoding="utf-8")
            self.invoke("replay", str(file), expected=2)


if __name__ == "__main__":
    unittest.main()

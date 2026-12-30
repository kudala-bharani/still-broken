"""Check the archived #104 experiment, its isolation and the exact downloadable unittest."""

from __future__ import annotations

import ast
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import re
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

if __name__ == "__main__" and not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from benchmarks import mutations as study
from stillbroken.runner import export_test, preview_checks, run_matrix
from stillbroken.runner._pins import PINS, verified, wheel_dir

EXPORT = "test_jsonpath_mapping.py"


class MutationTests(unittest.TestCase):
    def test_six_unchanged_checks_and_one_extra_control(self):
        with (
            patch("subprocess.run", side_effect=AssertionError),
            patch("socket.socket", side_effect=AssertionError),
        ):
            result = study.load_results()
            source = study.extended_test()
        params = {"field": "c", "operations": "both", "inputs": "both"}
        self.assertEqual(result["params"], params)
        base = preview_checks("jsonpath-nonmapping", params)
        self.assertEqual(
            result["checks"][:-1],
            [{**{k: v for k, v in c.items() if k != "code"}, "suite": "recipe"} for c in base],
        )
        self.assertEqual(result["checks"][-1]["id"], "update-userdict")
        original = export_test("jsonpath-nonmapping", params)
        self.assertTrue(source.startswith(original.partition('if __name__ == "__main__":')[0]))
        self.assertEqual(source.count("    def test_"), 7)
        self.assertNotRegex(source, r"stillbroken|benchmarks|Fields\.update|subprocess")
        ast.parse(source)

    def test_mutants_fail_different_assertions(self):
        result = study.load_results()
        failures = {
            row["id"]: {c["id"] for c in result["checks"] if row["observed"][c["id"]] != c["expected"]}
            for row in result["variants"]
        }
        self.assertEqual(
            failures,
            {
                "original": {"update-list", "update-string"},
                "pr-guard": set(),
                "dict-only": {"update-userdict"},
                "no-update": {"update-dict", "update-userdict"},
                "released": set(),
                "bypass": {"update-list", "update-string"},
            },
        )
        mutants = {r["id"]: r for r in result["variants"] if r["kind"] == "mutant"}
        self.assertEqual(set(mutants), {"dict-only", "no-update", "bypass"})
        self.assertEqual(mutants["dict-only"]["observed"]["update-userdict"], "{'c': 1}")

    def test_check_rejects_changed_observations_even_if_counts_match(self):
        saved = study.load_results()
        saved["variants"][0]["observed"]["update-list"] = "Different failure"
        with (
            patch.object(Path, "read_text", return_value=json.dumps(saved)),
            self.assertRaisesRegex(ValueError, "observations"),
        ):
            study.load_results()
        with (
            patch.object(study, "_invoke", side_effect=[r["observed"] for r in saved["variants"]]) as run,
            redirect_stderr(StringIO()) as stderr,
            self.assertRaises(SystemExit),
        ):
            study.main(["--check"])
        self.assertEqual([call.args[0] for call in run.call_args_list], list(study.VARIANTS))
        self.assertIn("Fresh observations differ", stderr.getvalue())

    def test_corrupt_wheel_prevents_execution_and_preserves_archive(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.dict(os.environ, STILLBROKEN_WHEELS=tmp),
            patch.object(study, "SNAPSHOT", Path(tmp) / "result.json"),
            patch("subprocess.run") as launch,
        ):
            pin = PINS["jsonpath-ng"]["1.8.0"]
            (Path(tmp) / pin["filename"]).write_bytes(b"0" * pin["size"])
            study.SNAPSHOT.write_bytes(b"previous")
            with redirect_stderr(StringIO()) as stderr, self.assertRaises(SystemExit):
                study.main(["--write"])
            self.assertIn("Integrity check failed", stderr.getvalue())
            self.assertEqual(study.SNAPSHOT.read_bytes(), b"previous")
            launch.assert_not_called()

    def test_timeout_cleans_staging_area(self):
        with (
            patch.object(study, "verified", return_value=b"wheel"),
            patch("subprocess.run", side_effect=subprocess.TimeoutExpired("worker", 8)) as launch,
            self.assertRaises(subprocess.TimeoutExpired),
        ):
            study._invoke("dict-only")
        args, options = launch.call_args
        self.assertEqual(args[0][1], "-IBS")
        self.assertEqual(args[0][-2:], ["--worker", "dict-only"])
        self.assertFalse(options.get("shell", False))
        self.assertEqual(set(options["env"]), {"HOME", "TMPDIR", "TZ", "LANG"})
        self.assertEqual(options["timeout"], 8)
        self.assertFalse(Path(options["cwd"]).exists())


@unittest.skipUnless(wheel_dir().exists(), "The two pinned jsonpath-ng wheels are required for replay.")
class ReplayTests(unittest.TestCase):
    def test_live_results_and_unmodified_releases(self):
        with redirect_stdout(StringIO()):
            self.assertEqual(study.main(["--check"]), 0)
        saved = study.load_results()
        releases = {r["version"]: r for r in saved["variants"] if r["kind"] == "release"}
        matrix = run_matrix(study.PROBE, study.PARAMS, list(releases))
        for release in matrix["releases"]:
            self.assertIsNone(release["error"])
            original = releases[release["version"]]["observed"]
            self.assertEqual(
                {c["id"]: c["observed"] for c in release["checks"]},
                {c.id: original[c.id] for c in study.RECIPE},
            )

    def test_standalone_export_agrees_for_every_variant(self):
        saved = study.load_results()
        for row in saved["variants"]:
            with self.subTest(variant=row["id"]), tempfile.TemporaryDirectory() as tmp:
                pin = PINS["jsonpath-ng"][row["version"]]
                (Path(tmp) / pin["filename"]).write_bytes(verified(wheel_dir() / pin["filename"], pin))
                (Path(tmp) / EXPORT).write_bytes(study.extended_test().encode())
                result = subprocess.run(
                    [sys.executable, "-IBS", str(Path(__file__).resolve()), "--export", row["id"]],
                    cwd=tmp,
                    env={"HOME": tmp, "TMPDIR": tmp, "TZ": "UTC", "LANG": "C.UTF-8"},
                    stdin=subprocess.DEVNULL,
                    timeout=8,
                    capture_output=True,
                    text=True,
                )
                expected = {
                    c["id"].replace("-", "_")
                    for c in saved["checks"]
                    if row["observed"][c["id"]] != c["expected"]
                }
                self.assertIn("Ran 7 tests", result.stderr, result.stderr)
                self.assertNotIn("ERROR:", result.stderr)
                failures = re.findall(r"FAIL: test_(?:symptom|control)_(\w+)", result.stderr)
                self.assertEqual(set(failures), expected)
                self.assertEqual(result.returncode, int(bool(expected)), result.stderr)


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--export" and sys.flags.isolated:
        # The test-only harness runs just our fixed export in the same restricted wheel environment.
        study._load_variant(sys.argv[2])
        if Path(EXPORT).read_bytes() != study.extended_test().encode():
            raise ValueError("The staged unittest differs from the fixed export.")
        sys.argv = [EXPORT]
        runpy.run_path(EXPORT, run_name="__main__")
    else:
        unittest.main()

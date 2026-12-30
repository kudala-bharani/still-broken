"""Integration tests against pinned PyPI artifacts. Fetch them once, then test offline."""

from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from stillbroken.runner import catalog, export_test, preview_checks, release_info, run_matrix
from stillbroken.runner._pins import PINS, dependencies, verified, wheel_dir

# Expected behavior of the *selected inputs* on the pinned set. A passing sample
# is not a claim that the entire release is free of bugs.
FAILURES = {
    "click-typed-flag": {"8.2.0"},
    "click-optional-value": {"8.3.0", "8.3.1"},
    "click-exit-stderr": {"8.2.0"},
    "click-parameter-source": {"8.4.0"},
    "click-float-clamp": set(PINS["click"]),
    "jsonpath-nonmapping": {"1.7.0"},
    "jsonpath-negative-index": {"1.7.0", "1.8.0"},
    "jsonpath-full-path": {"1.8.0"},
    "pydash-sample-size": set(PINS["pydash"]),
    "pydash-range-index": set(PINS["pydash"]),
}


def expected(probe, version):
    if (probe, version) == ("jsonpath-nonmapping", "1.8.0"):
        return "partial"
    return "fail" if version in FAILURES[probe] else "pass"


def standalone(probe, package, version):
    """Run the exported file without the repository or the developer's site packages."""
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        source = root / "test_release.py"
        source.write_text(export_test(probe, {}), encoding="utf-8")
        paths = []
        for name, tag in ((package, version), *dependencies(package, version)):
            pin = PINS[name][tag]
            wheel = root / pin["filename"]
            wheel.write_bytes(verified(wheel_dir() / pin["filename"], pin))
            paths.append(str(wheel))
        # This is the same standalone file a user downloads. Only the interpreter
        # environment is supplied by the test harness, never a report or prompt.
        bootstrap = (
            "import runpy, sys; sys.path.extend(sys.argv[2:]); "
            "sys.argv = sys.argv[1:2]; runpy.run_path(sys.argv[0], run_name='__main__')"
        )
        return subprocess.run(
            [sys.executable, "-IBS", "-c", bootstrap, str(source), *paths],
            cwd=folder,
            env={"HOME": folder, "TMPDIR": folder, "LANG": "C.UTF-8"},
            capture_output=True,
            text=True,
            timeout=10,
        )


@unittest.skipUnless(wheel_dir().exists(), "Run scripts/fetch_wheels.py for the offline integration suite.")
class ReleaseTests(unittest.TestCase):
    def test_offline_artifact_and_notices_checks(self):
        project = Path(__file__).resolve().parents[1]
        cmds = (
            ["scripts/fetch_wheels.py", "--verify-only"],
            ["scripts/wheel_notices.py", "--check", "docs/wheel-notices.txt"],
        )
        for args in cmds:
            with self.subTest(command=args[0]):
                result = subprocess.run(
                    [sys.executable, "-IBS", *args],
                    cwd=project,
                    capture_output=True,
                    env={"STILLBROKEN_WHEELS": str(wheel_dir())},
                    text=True,
                    timeout=15,
                )
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_every_pinned_release(self):
        for item in catalog():
            probe = item["id"]
            views = preview_checks(probe, {})
            versions = [r["version"] for r in release_info(item["package"])]
            result = run_matrix(probe, {}, list(reversed(versions)))
            self.assertEqual([r["version"] for r in result["releases"]], versions)
            self.assertEqual(result["repeats"], 3)
            for row in result["releases"]:
                version = row["version"]
                with self.subTest(probe=probe, version=version):
                    self.assertIsNone(row["error"])
                    self.assertEqual(row["status"], expected(probe, version))
                    self.assertEqual(len(views), len(row["checks"]))
                    for planned, actual in zip(views, row["checks"]):
                        self.assertEqual(planned, {k: actual[k] for k in planned})
                        if actual["kind"] == "control":
                            self.assertEqual(actual["status"], "pass")

    def test_exported_tests_agree_with_runner(self):
        full = os.environ.get("STILLBROKEN_EXHAUSTIVE") == "1"
        for item in catalog():
            key = item["id"]
            # One version per observed status by default, or each version on request.
            versions = list(PINS[item["package"]])
            if not full:
                versions = list({expected(key, v): v for v in versions}.values())
            matrix = run_matrix(key, {}, versions)
            for row in matrix["releases"]:
                with self.subTest(probe=key, version=row["version"]):
                    result = standalone(key, item["package"], row["version"])
                    failed = {c["id"].replace("-", "_") for c in row["checks"] if c["status"] == "fail"}
                    self.assertIn(f"Ran {len(row['checks'])} tests", result.stderr)
                    self.assertNotIn("ERROR:", result.stderr)
                    self.assertNotIn("FAIL: test_control", result.stderr)
                    self.assertEqual(set(re.findall(r"FAIL: test_symptom_(\w+)", result.stderr)), failed)
                    self.assertEqual(result.returncode, int(bool(failed)), result.stderr)

    def test_parameter_changes_can_remove_or_narrow_a_symptom(self):
        examples = [
            ("click-typed-flag", {"name": "version", "typed": True}, "8.2.0", "fail"),
            ("click-typed-flag", {"name": "help", "typed": False}, "8.2.0", "pass"),
            ("click-optional-value", {"name": "my-name", "kind": "string"}, "8.3.1", "fail"),
            ("click-optional-value", {"name": "my-name", "kind": "string"}, "8.3.2", "pass"),
            ("click-parameter-source", {"name": "default"}, "8.4.0", "fail"),
            ("click-exit-stderr", {"exit_code": 2}, "8.2.0", "fail"),
            ("click-float-clamp", {"minimum": -40, "maximum": -10}, "8.5.1", "fail"),
            ("jsonpath-nonmapping", {"operations": "filter"}, "1.8.0", "pass"),
            ("jsonpath-nonmapping", {"field": "where", "operations": "update"}, "1.8.0", "fail"),
            ("jsonpath-negative-index", {"size": 2, "index": -2}, "1.8.0", "pass"),
            ("jsonpath-full-path", {"field": "label"}, "1.8.0", "fail"),
            ("pydash-sample-size", {"count": 2}, "8.1.0", "pass"),
            ("pydash-sample-size", {"count": 64, "size": 2}, "8.1.0", "pass"),
            ("pydash-range-index", {"from_index": 1, "target": 50}, "8.1.0", "fail"),
        ]
        for key, params, version, status in examples:
            with self.subTest(probe=key, params=params, version=version):
                row = run_matrix(key, params, [version])["releases"][0]
                self.assertEqual(row["status"], status, row["checks"])


if __name__ == "__main__":
    unittest.main()
